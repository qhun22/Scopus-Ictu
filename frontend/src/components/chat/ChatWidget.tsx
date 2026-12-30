import { useEffect, useLayoutEffect, useRef, useState } from "react";
import { createPortal } from "react-dom";
import { Link, useLocation, useNavigate } from "react-router-dom";
import { Bot, RotateCcw, Send, X } from "lucide-react";
import { getChatbotStatus, sendChatbotMessage, type ChatTurn } from "../../api/chatbot";
import { ApiError } from "../../api/client";
import { useI18n } from "../../i18n";
import { useAuth } from "../../contexts/AuthContext";
import { getAppScrollTop, lockAppScroll } from "../../utils/appScroll";

const HINT_KEY = "scopus-chat-hint-dismissed";
const HINT_AFTER_PX = 1200;

interface Bubble extends ChatTurn {
  outOfScope?: boolean;
  error?: boolean;
}

const STORAGE_KEY = "chatbot.history";

// Only relative app links are interactive; HTML and external URLs remain plain text.
const PAGE_PATH = /(\[[^\]\n]+\]\(\/[a-z][a-zA-Z0-9_/?=&%#.+~-]*\)|(?:^|(?<=[\s(:]))\/[a-z][a-z0-9-]*(?:\/[a-z0-9-]+)*(?:\?[a-zA-Z0-9_~%=&.+-]+)?)/g;

/** Page paths become in-app links; everything else stays plain text (no HTML injection). */
function linkify(text: string, keyBase: string) {
  return text.split(PAGE_PATH).map((part, i) => {
    const labeled = part.match(/^\[([^\]\n]+)\]\((\/[a-z][a-zA-Z0-9_/?=&%#.+~-]*)\)$/);
    const path = labeled?.[2] ?? (/^\/[a-z]/.test(part) ? part : null);
    if (!path) return <span key={`${keyBase}-t${i}`}>{part}</span>;
    return (
      <Link
        key={`${keyBase}-l${i}`}
        to={path}
        className="font-medium text-[#3A5FC3] underline underline-offset-2"
      >
        {labeled?.[1] ?? part}
      </Link>
    );
  });
}

/** **bold** → <strong>, page paths → links. */
function inline(text: string, keyBase: string) {
  return text.split(/(\*\*[^*]+\*\*)/g).map((part, i) =>
    part.startsWith("**") && part.endsWith("**") && part.length > 4 ? (
      <strong key={`${keyBase}-${i}`} className="font-semibold">
        {linkify(part.slice(2, -2), `${keyBase}-${i}`)}
      </strong>
    ) : (
      <span key={`${keyBase}-${i}`}>{linkify(part, `${keyBase}-${i}`)}</span>
    ),
  );
}

/** Minimal, safe rendering of the reply: paragraphs, "- " bullets and "1. " steps. */
function RichText({ text }: { text: string }) {
  const blocks: JSX.Element[] = [];
  let list: { ordered: boolean; items: string[] } | null = null;
  const flush = () => {
    if (!list) return;
    const { ordered, items } = list;
    const key = `l${blocks.length}`;
    blocks.push(
      ordered ? (
        <ol key={key} className="ml-5 list-decimal space-y-0.5">
          {items.map((it, i) => <li key={i}>{inline(it, `${key}-${i}`)}</li>)}
        </ol>
      ) : (
        // "- " items are shown as plain lines (no bullet dots), one idea per line.
        <div key={key} className="space-y-0.5">
          {items.map((it, i) => <p key={i}>{inline(it, `${key}-${i}`)}</p>)}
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
    if (line) blocks.push(<p key={`p${blocks.length}`}>{inline(line, `p${blocks.length}`)}</p>);
  }
  flush();
  return <div className="space-y-1.5 break-words">{blocks}</div>;
}

function loadHistory(storageKey: string): Bubble[] {
  try {
    const raw = localStorage.getItem(storageKey);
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
  const role: ChatRole =
    user?.role === "ADMIN" || user?.role === "REVIEWER" || user?.role === "LECTURER" ? user.role : "GUEST";
  return <ChatSession key={storageKey} storageKey={storageKey} role={role} />;
}

type ChatRole = "GUEST" | "LECTURER" | "REVIEWER" | "ADMIN";

function ChatSession({ storageKey, role }: { storageKey: string; role: ChatRole }) {
  const { t, locale } = useI18n();
  const c = t.chatbot;
  const lang: "vi" | "en" = locale === "en" ? "en" : "vi";
  const location = useLocation();
  const navigate = useNavigate();
  const open = new URLSearchParams(location.search).get("chat") === "open";
  const dialogRef = useRef<HTMLDialogElement>(null);
  const openChat = () => {
    const params = new URLSearchParams(location.search);
    params.set("chat", "open");
    navigate({ pathname: location.pathname, search: params.toString(), hash: location.hash },
      { state: { ...location.state, chatbotOverlay: true } });
  };
  const closeChat = () => {
    (document.activeElement as HTMLElement | null)?.blur();
    if (location.state?.chatbotOverlay) navigate(-1);
    else {
      const params = new URLSearchParams(location.search);
      params.delete("chat");
      navigate({ pathname: location.pathname, search: params.toString(), hash: location.hash }, { replace: true });
    }
  };
  const [enabled, setEnabled] = useState<boolean | null>(null);
  // Soft "need help?" tip beside the launcher once the reader has scrolled far down;
  // hidden for the rest of the browser session after it is dismissed or the chat is opened.
  const [hintDismissed, setHintDismissed] = useState(() => {
    try { return sessionStorage.getItem(HINT_KEY) === "1"; } catch { return false; }
  });
  const [hintVisible, setHintVisible] = useState(false);
  const dismissHint = () => {
    setHintDismissed(true);
    try { sessionStorage.setItem(HINT_KEY, "1"); } catch { /* storage unavailable */ }
  };
  useEffect(() => {
    if (hintDismissed) return;
    const el = document.querySelector<HTMLElement>("[data-app-scroll]");
    const onScroll = () => setHintVisible(getAppScrollTop() > HINT_AFTER_PX);
    onScroll();
    el?.addEventListener("scroll", onScroll, { passive: true });
    window.addEventListener("scroll", onScroll, { passive: true });
    return () => {
      el?.removeEventListener("scroll", onScroll);
      window.removeEventListener("scroll", onScroll);
    };
  }, [hintDismissed, location.pathname]);
  useEffect(() => {
    if (open && !hintDismissed) dismissHint();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [open]);
  const [bubbles, setBubbles] = useState<Bubble[]>(() => loadHistory(storageKey));
  const [input, setInput] = useState("");
  const [busy, setBusy] = useState(false);
  const listRef = useRef<HTMLDivElement>(null);

  useLayoutEffect(() => {
    if (!open || !dialogRef.current) return;
    const dialog = dialogRef.current;
    const mobile = window.matchMedia("(max-width: 767px)");
    let unlock: (() => void) | undefined;
    const viewport = window.visualViewport;
    const resize = () => {
      dialog.style.setProperty("--chat-height", `${viewport?.height ?? window.innerHeight}px`);
      dialog.style.setProperty("--chat-top", `${viewport?.offsetTop ?? 0}px`);
    };
    const updateMode = () => {
      if (dialog.open) dialog.close();
      unlock?.();
      unlock = undefined;
      dialog.setAttribute("aria-modal", String(mobile.matches));
      if (mobile.matches) {
        unlock = lockAppScroll();
        resize();
        dialog.showModal();
      } else {
        dialog.show();
      }
    };
    resize();
    updateMode();
    mobile.addEventListener("change", updateMode);
    viewport?.addEventListener("resize", resize);
    viewport?.addEventListener("scroll", resize);
    window.addEventListener("resize", resize);
    return () => {
      viewport?.removeEventListener("resize", resize);
      viewport?.removeEventListener("scroll", resize);
      window.removeEventListener("resize", resize);
      mobile.removeEventListener("change", updateMode);
      if (dialog.open) dialog.close();
      unlock?.();
    };
  }, [open]);

  useEffect(() => {
    if (!open || enabled !== null) return;
    getChatbotStatus()
      .then((s) => setEnabled(s.enabled))
      .catch(() => setEnabled(false));
  }, [open, enabled]);

  useEffect(() => {
    try {
      localStorage.setItem(storageKey, JSON.stringify(bubbles.slice(-60)));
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
        .slice(-20)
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
      {!open && !hintDismissed && hintVisible && (
        <div
          className="fixed bottom-[30px] right-[84px] z-50 hidden max-w-[15rem] items-center gap-1 rounded-[5px] border border-slate-200 bg-white/95 py-1.5 pl-3 pr-1 text-sm text-slate-600 shadow-md backdrop-blur animate-in fade-in sm:flex"
          data-testid="chat-hint"
        >
          <button type="button" onClick={openChat} className="text-left hover:text-brand cursor-pointer">
            {c.hint}
          </button>
          <button
            type="button"
            onClick={dismissHint}
            aria-label={c.hintDismiss}
            title={c.hintDismiss}
            className="flex h-6 w-6 shrink-0 items-center justify-center rounded-[5px] text-slate-400 hover:bg-slate-100 hover:text-slate-600 cursor-pointer"
          >
            <X className="h-3.5 w-3.5" aria-hidden="true" />
          </button>
        </div>
      )}

      {/* The launcher stays visible beside the panel and toggles it open/closed. */}
      {(
        <button
          type="button"
          onClick={open ? closeChat : openChat}
          aria-expanded={open}
          className="fixed bottom-6 right-6 z-50 flex h-12 w-12 items-center justify-center rounded-full drop-shadow-lg transition-transform hover:scale-105 focus:outline-none focus-visible:ring-2 focus-visible:ring-[#3A5FC3]/40 focus-visible:ring-offset-2 cursor-pointer"
          aria-label={open ? c.close : c.open}
          title={open ? c.close : c.open}
        >
          {/* Chat-bubble launcher: round bubble with a tail at the lower left. */}
          <svg viewBox="0 0 48 48" className="h-12 w-12" aria-hidden="true">
            <defs>
              <linearGradient id="chat-launcher-fill" x1="0" y1="0" x2="1" y2="1">
                <stop offset="0" stopColor="#4F8CFF" />
                <stop offset="1" stopColor="#3A5FC3" />
              </linearGradient>
            </defs>
            <path
              fill="url(#chat-launcher-fill)"
              d="M24 3C12.4 3 3 11.7 3 22.6c0 6 2.9 11.4 7.5 15V45l7-3.9c2.1.6 4.3.9 6.5.9 11.6 0 21-8.7 21-19.4S35.6 3 24 3z"
            />
            <circle cx="15" cy="23" r="2.8" fill="#fff" />
            <circle cx="24" cy="23" r="2.8" fill="#fff" />
            <circle cx="33" cy="23" r="2.8" fill="#fff" />
          </svg>
        </button>
      )}

      {open && createPortal(
        <dialog
          ref={dialogRef}
          aria-label={c.title}
          className="chat-fullscreen flex flex-col overflow-hidden bg-white text-sm text-slate-800"
          onCancel={(event) => { event.preventDefault(); closeChat(); }}
          onKeyDown={(event) => {
            if (event.key === "Escape") { event.preventDefault(); closeChat(); }
          }}
        >
          <header className="flex shrink-0 items-center gap-3 border-b border-slate-200 bg-[#3A5FC3] px-4 py-3 text-white">
            <Bot className="mt-0.5 h-5 w-5 shrink-0" strokeWidth={1.8} />
            <div className="min-w-0 flex-1">
              <p className="font-bold leading-tight">{c.title}</p>
            </div>
            <div className="flex shrink-0 items-center gap-1">
              <button
                type="button"
                onClick={() => setBubbles([])}
                disabled={busy || bubbles.length === 0}
                aria-label={c.clear}
                title={c.clear}
                className="flex h-8 w-8 items-center justify-center rounded-[5px] hover:bg-white/15 disabled:cursor-default disabled:opacity-50 cursor-pointer"
              >
                <RotateCcw className="h-4 w-4" strokeWidth={2} aria-hidden="true" />
              </button>
              <button
                type="button"
                onClick={closeChat}
                autoFocus
                aria-label={c.close}
                title={c.close}
                className="flex h-8 w-8 items-center justify-center rounded-[5px] hover:bg-white/15 cursor-pointer"
              >
                <X className="h-5 w-5" strokeWidth={2} aria-hidden="true" />
              </button>
            </div>
          </header>

          <div ref={listRef} className="min-h-0 flex-1 overflow-y-auto overscroll-contain bg-slate-50 px-3 py-3 text-sm">
            <div className="mx-auto w-full max-w-4xl space-y-3 [overflow-wrap:anywhere]">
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
                {c.examples[role].map((q) => (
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
                    <RichText text={b.content} />
                  )}
                </div>
              ),
            )}

            {busy && <div className="text-[13px] italic text-slate-500">{c.thinking}</div>}
            </div>
          </div>

          <form
            onSubmit={(e) => {
              e.preventDefault();
              void send(input);
            }}
            className="shrink-0 border-t border-slate-200 bg-white p-3"
          >
            <div className="mx-auto flex w-full max-w-4xl items-end gap-2">
              <textarea
                value={input}
                onChange={(e) => setInput(e.target.value)}
                onKeyDown={(e) => {
                  if (e.key === "Enter" && !e.shiftKey && !e.nativeEvent.isComposing && e.keyCode !== 229) {
                    e.preventDefault();
                    void send(input);
                  }
                }}
                rows={2}
                maxLength={1000}
                spellCheck={false}
                aria-label={c.placeholder}
                disabled={!enabled || busy}
                placeholder={c.placeholder}
                className="max-h-28 min-h-16 min-w-0 flex-1 resize-none rounded-[5px] border border-slate-300 bg-white px-3 py-2 text-base leading-6 text-slate-800 placeholder:text-slate-500 focus:border-slate-400 focus:outline-none disabled:bg-slate-50"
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
        </dialog>, document.body
      )}
    </>
  );
}
