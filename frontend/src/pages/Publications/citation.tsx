import { Fragment, type ReactNode } from "react";
import { Link } from "react-router-dom";
import type { PublicationListAuthor, PublicationListItem } from "../../types/publication";

/** IEEE: list every author up to this many, otherwise the first author + "et al.". */
const IEEE_AUTHOR_LIMIT = 6;
const SCOPUS_ID_RE = /^\d{5,15}$/;

/** One given-name word → its initial, keeping hyphenated parts: "Khanh-Linh" → "K.-L.", "A.A." → "A. A.". */
function initialsOf(given: string): string {
  return given
    .split(/\s+/)
    .flatMap((word) => word.split(/\.(?=\S)/)) // "A.A." → ["A", "A."]
    .map((word) => word.replace(/\.+$/, ""))
    .filter(Boolean)
    .map((word) =>
      word
        .split("-")
        .filter(Boolean)
        .map((part) => `${Array.from(part)[0].toUpperCase()}.`)
        .join("-"),
    )
    .join(" ");
}

/**
 * Display-only IEEE short form of a Scopus preferred name ("Last, Given" → "G. Last").
 * Names without a comma are shown unchanged; the stored name is never modified.
 */
export function ieeeAuthorName(preferredName: string): string {
  const name = preferredName.trim();
  const comma = name.indexOf(",");
  if (comma <= 0) return name;
  const last = name.slice(0, comma).trim();
  const given = name.slice(comma + 1).trim();
  const initials = given ? initialsOf(given) : "";
  return initials ? `${initials} ${last}` : last;
}

export function doiParts(doi: string | null): { bare: string; href: string } | null {
  if (!doi) return null;
  const bare = doi.trim().replace(/^https?:\/\/(dx\.)?doi\.org\//i, "").replace(/^doi:\s*/i, "");
  return /^10\.\d{4,9}\/\S+$/.test(bare) ? { bare, href: `https://doi.org/${bare}` } : null;
}

/** Join pieces IEEE-style: "A", "A and B", "A, B, and C". */
function joinAuthors(nodes: ReactNode[]): ReactNode {
  if (nodes.length <= 1) return nodes[0] ?? null;
  if (nodes.length === 2) return <>{nodes[0]} and {nodes[1]}</>;
  return nodes.map((node, i) => (
    <Fragment key={i}>
      {i > 0 && (i === nodes.length - 1 ? ", and " : ", ")}
      {node}
    </Fragment>
  ));
}

const clean = (v: string | null | undefined) => v?.trim() || null;

interface CitationLabels {
  noAuthors: string;
  noYear: string;
  internalAuthorTitle: string;
  scopusAuthorTitle: string;
}

interface Props {
  pub: PublicationListItem;
  number: number;
  labels: CitationLabels;
  title: ReactNode;
  badges: ReactNode;
  onInternalNavigate?: () => void;
  /** Scopus ID of the author the list is filtered by; that name gets a soft highlight. */
  highlightScopusId?: string;
  /** Digits of the largest number on the page, so the number column is only as wide as needed. */
  numberDigits?: number;
}

/** One entry of the IEEE-like citation list. Shows only metadata the record actually has. */
export default function CitationEntry({ pub, number, labels, title, badges, onInternalNavigate, highlightScopusId, numberDigits = 2 }: Props) {
  const authors: PublicationListAuthor[] =
    pub.authors && pub.authors.length
      ? pub.authors
      : (pub.author_names ?? []).map((preferred_name, i) => ({
          author_order: i + 1,
          scopus_id: "",
          preferred_name,
          approved_ictu_link: false,
        }));

  const isHighlighted = (a: PublicationListAuthor) => !!highlightScopusId && a.scopus_id.trim() === highlightScopusId;
  const renderAuthor = (a: PublicationListAuthor) => {
    const node = renderAuthorLink(a);
    return isHighlighted(a) ? (
      <mark className="rounded-[3px] bg-amber-100 px-0.5 text-inherit" data-author-highlight="true">{node}</mark>
    ) : node;
  };
  const renderAuthorLink = (a: PublicationListAuthor) => {
    const short = ieeeAuthorName(a.preferred_name);
    const sid = a.scopus_id.trim();
    if (a.approved_ictu_link && SCOPUS_ID_RE.test(sid)) {
      return (
        <Link
          to={`/publications?scopus_id=${encodeURIComponent(sid)}`}
          onClick={onInternalNavigate}
          title={`${a.preferred_name} — ${labels.internalAuthorTitle}`}
          className="font-medium text-brand underline decoration-brand/70 underline-offset-2 hover:decoration-2"
          data-author-link="internal"
        >
          {short}
        </Link>
      );
    }
    if (SCOPUS_ID_RE.test(sid)) {
      return (
        <a
          href={`https://www.scopus.com/authid/detail.uri?authorId=${sid}`}
          target="_blank"
          rel="noopener noreferrer"
          title={`${a.preferred_name} — ${labels.scopusAuthorTitle}`}
          className="text-slate-700 underline decoration-slate-400 decoration-dotted underline-offset-2 hover:text-brand hover:decoration-brand"
          data-author-link="scopus"
        >
          {short}
        </a>
      );
    }
    return <span title={a.preferred_name}>{short}</span>;
  };

  const named = authors.filter((a) => a.preferred_name.trim());
  let authorNode: ReactNode;
  if (!named.length) authorNode = <span className="text-slate-500">{labels.noAuthors}</span>;
  else if (named.length > IEEE_AUTHOR_LIMIT)
    authorNode = (
      <>
        {renderAuthor(named[0])}
        {/* Keep the filtered author visible even when the list is shortened to "et al." */}
        {named.slice(1).filter(isHighlighted).map((a) => <Fragment key={a.author_order}>, {renderAuthor(a)}</Fragment>)}{" "}
        <i title={named.map((a) => a.preferred_name).join("; ")} className="cursor-help">et al.</i>
      </>
    );
  else authorNode = joinAuthors(named.map((a) => <Fragment key={a.author_order}>{renderAuthor(a)}</Fragment>));

  const source = clean(pub.source_title);
  const isConference = /conference/i.test(pub.document_type ?? "");
  const volume = clean(pub.volume);
  const issue = clean(pub.issue);
  const pageStart = clean(pub.page_start);
  const pageEnd = clean(pub.page_end);
  const artNo = clean(pub.art_no);
  const doi = doiParts(pub.doi);

  const details: string[] = [];
  if (volume) details.push(`vol. ${volume}`);
  if (issue) details.push(`no. ${issue}`);
  if (pageStart && pageEnd && pageStart !== pageEnd) details.push(`pp. ${pageStart}–${pageEnd}`);
  else if (pageStart) details.push(`p. ${pageStart}`);
  if (artNo) details.push(`Art. no. ${artNo}`);
  details.push(pub.year != null ? String(pub.year) : labels.noYear);

  return (
    <li className="flex min-w-0 gap-3 px-3.5 py-3 sm:px-4" data-testid="citation-entry">
      <span className="shrink-0 text-right text-sm leading-6 tabular-nums text-slate-500" style={{ width: `${numberDigits + 2}ch` }}>[{number}]</span>
      <div className="min-w-0 flex-1 space-y-1 text-sm leading-6 text-slate-700">
        <p className="break-words">
          {authorNode}, “{title},”{" "}
          {source && (
            <>
              {isConference && "in "}
              <i>{source}</i>,{" "}
            </>
          )}
          {details.join(", ")}
          {doi ? (
            <>
              , doi:{" "}
              <a href={doi.href} target="_blank" rel="noopener noreferrer" className="break-all text-brand hover:underline">
                {doi.bare}
              </a>
              .
            </>
          ) : (
            "."
          )}
        </p>
        {badges}
      </div>
    </li>
  );
}
