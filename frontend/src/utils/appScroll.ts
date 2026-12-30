const DOCUMENT_SCROLL_QUERY = "(max-width: 1279px)";

export function usesDocumentScroll(): boolean {
  return window.matchMedia(DOCUMENT_SCROLL_QUERY).matches;
}

export function getAppScrollElement(): HTMLElement | null {
  return usesDocumentScroll()
    ? document.scrollingElement as HTMLElement | null
    : document.querySelector<HTMLElement>("[data-app-scroll]");
}

export function getAppScrollTop(): number {
  return usesDocumentScroll() ? window.scrollY : getAppScrollElement()?.scrollTop ?? 0;
}

export function scrollAppTo(top: number, behavior: ScrollBehavior = "instant"): void {
  if (usesDocumentScroll()) window.scrollTo({ top, behavior });
  else getAppScrollElement()?.scrollTo({ top, behavior });
}

/** Lock only while a full-screen overlay is open; restore the same route's position. */
export function lockAppScroll(): () => void {
  const body = document.body;
  const previous = { position: body.style.position, top: body.style.top,
    left: body.style.left, width: body.style.width, overflow: body.style.overflow };
  const top = window.scrollY;
  const routeKey = () => {
    const params = new URLSearchParams(window.location.search);
    params.delete("chat");
    params.sort();
    return `${window.location.pathname}?${params}`;
  };
  const route = routeKey();
  const documentScroll = usesDocumentScroll();
  body.style.overflow = "hidden";
  if (documentScroll) {
    body.style.position = "fixed";
    body.style.top = `-${top}px`;
    body.style.left = "0";
    body.style.width = "100%";
  }
  return () => {
    Object.assign(body.style, previous);
    if (documentScroll) window.scrollTo({ top: route === routeKey() ? top : 0, behavior: "instant" });
  };
}
