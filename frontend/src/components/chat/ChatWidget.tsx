import { useEffect, useRef, useState } from "react";
import { Link } from "react-router-dom";
import { Bot, Send, Trash2, X } from "lucide-react";
import { getChatbotStatus, sendChatbotMessage, type ChatTurn } from "../../api/chatbot";
import { ApiError } from "../../api/client";
import { useI18n } from "../../i18n";
import { useAuth } from "../../contexts/AuthContext";

interface Bubble extends ChatTurn {
  outOfScope?: boolean;
  error?: boolean;
}

const STORAGE_KEY = "chatbot.history";

// Only relative app links are interactive; HTML and external URLs remain plain text.
const PAGE_PATH = /(\[[^\]\n]+\]\(\/[a-z][a-zA-Z0-9_/?=&%#.+~-]*\)|(?:^|(?<=[\s(:]))\/[a-z][a-z0-9-]*(?:\/[a-z0-9-]+)*(?:\?[a-zA-Z0-9_~%=&.+-]+)?)/g;

/** Page paths become in-app links; everything else stays plain text (no HTML injection). */
function linkify(text: string, keyBase: string, onProfileLink: () => void) {
  return text.split(PAGE_PATH).map((part, i) => {
    const labeled = part.match(/^\[([^\]\n]+)\]\((\/[a-z][a-zA-Z0-9_/?=&%#.+~-]*)\)$/);
    const path = labeled?.[2] ?? (/^\/[a-z]/.test(part) ? part : null);
    if (!path) return <span key={`${keyBase}-t${i}`}>{part}</span>;
    return (
      <Link
        key={`${keyBase}-l${i}`}
        to={path}
        onClick={path.startsWith("/lecturers?lecturer_id=") ? onProfileLink : undefined}
        className="font-medium text-[#3A5FC3] underline underline-offset-2"
      >
        {labeled?.[1] ?? part}
      </Link>
    );
  });
}

/** **bold** → <strong>, page paths → links. */
function inline(text: string, keyBase: string, onProfileLink: () => void) {
  return text.split(/(\*\*[^*]+\*\*)/g).map((part, i) =>
    part.startsWith("**") && part.endsWith("**") && part.length > 4 ? (
      <strong key={`${keyBase}-${i}`} className="font-semibold">
        {linkify(part.slice(2, -2), `${keyBase}-${i}`, onProfileLink)}
      </strong>
    ) : (
      <span key={`${keyBase}-${i}`}>{linkify(part, `${keyBase}-${i}`, onProfileLink)}</span>
    ),
  );
}

/** Minimal, safe rendering of the reply: paragraphs, "- " bullets and "1. " steps. */
function RichText({ text, onProfileLink }: { text: string; onProfileLink: () => void }) {
  const blocks: JSX.Element[] = [];
  let list: { ordered: boolean; items: string[] } | null = null;
  const flush = () => {
    if (!list) return;
    const { ordered, items } = list;
    const key = `l${blocks.length}`;
    blocks.push(
      ordered ? (
        <ol key={key} className="ml-5 list-decimal space-y-0.5">
          {items.map((it, i) => <li key={i}>{inline(it, `${key}-${i}`, onProfileLink)}</li>)}
        </ol>
      ) : (
        // "- " items are shown as plain lines (no bullet dots), one idea per line.
        <div key={key} className="space-y-0.5">
          {items.map((it, i) => <p key={i}>{inline(it, `${key}-${i}`, onProfileLink)}</p>)}
        </div>
      ),
    );
    list = null;
  };
  // Inline code marks (`...`) mean nothing to readers; drop them so page paths become links.
  for (const raw of text.replace(/\r/g, "").replace(/`/g, "").split("\n")) {
    const line = raw.trim();
    const bullet = line.match(/^[-*•]\s+(.*)$/);
    const step = line.match(/^\d+[.)]\s+(.*)$/);
    if (bullet || step) {
      const ordered = Boolean(step);
      if (!list || list.ordered !== ordered) {
        flush();
        list = { ordered, items: [] };
      }
      list.items.push((bullet ?? step)![1]);
      continue;
    }
    flush();
    if (line) blocks.push(<p key={`p${blocks.length}`}>{inline(line, `p${blocks.length}`, onProfileLink)}</p>);
  }
  flush();
  return <div className="space-y-1.5 break-words">{blocks}</div>;
}

function loadHistory(storageKey: string): Bubble[] {
  try {
    const raw = sessionStorage.getItem(storageKey);
    return raw ? (JSON.parse(raw) as Bubble[]) : [];
  } catch {
    return [];
  }
}

export default function ChatWidget() {
  const { user } = useAuth();
  // Account/role changes remount the session, including any in-flight reply.
  // An ADMIN's private profile results must never remain visible after logout.
  const storageKey = `${STORAGE_KEY}:${user ? `${user.id}:${user.role}` : "guest"}`;
  return <ChatSession key={storageKey} storageKey={storageKey} />;
}

function ChatSession({ storageKey }: { storageKey: string }) {
  const { t, locale } = useI18n();
  const c = t.chatbot;
  const lang: "vi" | "en" = locale === "en" ? "en" : "vi";
  const [open, setOpen] = useState(false);
  const [enabled, setEnabled] = useState<boolean | null>(null);
  const [bubbles, setBubbles] = useState<Bubble[]>(() => loadHistory(storageKey));
  const [input, setInput] = useState("");
  const [busy, setBusy] = useState(false);
  const listRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    if (!open || enabled !== null) return;
    getChatbotStatus()
      .then((s) => setEnabled(s.enabled))
      .catch(() => setEnabled(false));
  }, [open, enabled]);

  useEffect(() => {
    try {
      sessionStorage.setItem(storageKey, JSON.stringify(bubbles.slice(-30)));
    } catch {
      /* storage unavailable: history simply is not kept */
    }
    listRef.current?.scrollTo({ top: listRef.current.scrollHeight, behavior: "smooth" });
  }, [bubbles, busy, storageKey]);

  // Opening the panel shows the end of the conversation, not its first message.
  useEffect(() => {
    if (!open) return;
    const frame = requestAnimationFrame(() => {
      listRef.current?.scrollTo({ top: listRef.current.scrollHeight });
    });
    return () => cancelAnimationFrame(frame);
  }, [open]);

  const send = async (text: string) => {
    const question = text.trim();
    if (!question || busy || !enabled) return;
    const next: Bubble[] = [...bubbles, { role: "user", content: question }];
    setBubbles(next);
    setInput("");
    setBusy(true);
    try {
      // Only real exchanges go back to the model; error bubbles stay local.
      const history: ChatTurn[] = next
        .filter((b) => !b.error)
        .slice(-10)
        .map(({ role, content }) => ({ role, content }));
      const res = await sendChatbotMessage(history, lang);
      setBubbles((prev) => [
        ...prev,
        {
          role: "assistant",
          content: res.reply,
          outOfScope: res.out_of_scope,
        },
      ]);
    } catch (error) {
      const message = error instanceof ApiError && error.message ? error.message : c.errorGeneric;
      setBubbles((prev) => [...prev, { role: "assistant", content: message, error: true }]);
    } finally {
      setBusy(false);
    }
  };

  return (
    <>
      {!open && (
        <button
          type="button"
          onClick={() => setOpen(true)}
          className="fixed bottom-6 right-6 z-50 flex h-11 w-11 items-center justify-center rounded-full bg-[#3A5FC3] text-white shadow-lg transition-transform hover:scale-105 focus:outline-none focus:ring-2 focus:ring-[#3A5FC3]/40 focus:ring-offset-2 cursor-pointer"
          aria-label={c.open}
          title={c.open}
        >
          <Bot className="h-5 w-5" strokeWidth={1.8} />
        </button>
      )}

      {open && (
        <section
          role="dialog"
          aria-label={c.title}
          className="fixed inset-x-3 bottom-3 z-50 flex h-[min(600px,calc(100dvh-1.5rem))] flex-col overflow-hidden rounded-[5px] border border-slate-200 bg-white shadow-2xl sm:inset-x-auto sm:right-6 sm:bottom-6 sm:w-[400px]"
        >
          <header className="flex items-start gap-3 border-b border-slate-200 bg-[#3A5FC3] px-4 py-3 text-white">
            <Bot className="mt-0.5 h-5 w-5 shrink-0" strokeWidth={1.8} />
            <div className="min-w-0 flex-1">
              <p className="font-bold leading-tight">{c.title}</p>
            </div>
            {bubbles.length > 0 && (
              <button
                type="button"
                onClick={() => setBubbles([])}
                disabled={busy}
                className="rounded p-1 hover:bg-white/15 disabled:opacity-50 cursor-pointer"
                aria-label={c.clear}
                title={c.clear}
              >
                <Trash2 className="h-4 w-4" />
              </button>
            )}
            <button
              type="button"
              onClick={() => setOpen(false)}
              className="rounded p-1 hover:bg-white/15 cursor-pointer"
              aria-label={c.close}
              title={c.close}
            >
              <X className="h-4 w-4" />
            </button>
          </header>

          <div ref={listRef} className="flex-1 space-y-3 overflow-y-auto bg-slate-50 px-3 py-3 text-[14px]">
            <div className="max-w-[85%] rounded-[5px] border border-slate-200 bg-white px-3 py-2 text-slate-700">
              {c.greeting}
            </div>

            {enabled === false && (
              <div className="rounded-[5px] border border-amber-300 bg-amber-50 px-3 py-2 text-amber-800">
                {c.notConfigured}
              </div>
            )}

            {bubbles.length === 0 && enabled && (
              <div className="flex flex-wrap gap-2">
                {c.examples.map((q) => (
                  <button
                    key={q}
                    type="button"
                    onClick={() => void send(q)}
                    className="rounded-[5px] border border-[#3A5FC3]/30 bg-white px-2.5 py-1 text-left text-[13px] text-[#3A5FC3] hover:bg-[#3A5FC3]/5 cursor-pointer"
                  >
                    {q}
                  </button>
                ))}
              </div>
            )}

            {bubbles.map((b, i) =>
              b.role === "user" ? (
                <div key={i} className="ml-auto max-w-[85%] whitespace-pre-wrap rounded-[5px] bg-[#3A5FC3] px-3 py-2 text-white">
                  {b.content}
                </div>
              ) : (
                <div
                  key={i}
                  className={`max-w-[90%] rounded-[5px] border px-3 py-2 ${
                    b.error
                      ? "border-rose-200 bg-rose-50 text-rose-700"
                      : b.outOfScope
                        ? "border-slate-200 bg-white text-slate-500"
                        : "border-slate-200 bg-white text-slate-800"
                  }`}
                >
                  {b.error || b.outOfScope ? (
                    <p className="whitespace-pre-wrap break-words">{b.content}</p>
                  ) : (
                    <RichText text={b.content} onProfileLink={() => setOpen(false)} />
                  )}
                </div>
              ),
            )}

            {busy && <div className="text-[13px] italic text-slate-500">{c.thinking}</div>}
          </div>

          <form
            onSubmit={(e) => {
              e.preventDefault();
              void send(input);
            }}
            className="border-t border-slate-200 bg-white p-2"
          >
            <div className="flex items-end gap-2">
              <textarea
                value={input}
                onChange={(e) => setInput(e.target.value)}
                onKeyDown={(e) => {
                  if (e.key === "Enter" && !e.shiftKey && !e.nativeEvent.isComposing && e.keyCode !== 229) {
                    e.preventDefault();
                    void send(input);
                  }
                }}
                rows={1}
                maxLength={1000}
                spellCheck={false}
                aria-label={c.placeholder}
                disabled={!enabled || busy}
                placeholder={c.placeholder}
                className="max-h-28 min-h-9 min-w-0 flex-1 resize-none rounded-[5px] border border-slate-200 px-3 py-2 text-[14px] text-slate-800 focus:border-slate-400 focus:outline-none disabled:bg-slate-50"
              />
              <button
                type="submit"
                disabled={!enabled || busy || !input.trim()}
                className="flex h-9 w-9 items-center justify-center rounded-[5px] bg-[#3A5FC3] text-white disabled:opacity-40 cursor-pointer"
                aria-label={c.send}
                title={c.send}
              >
                <Send className="h-4 w-4" />
              </button>
            </div>
          </form>
        </section>
      )}
    </>
  );
}
