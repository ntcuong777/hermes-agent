/** `ForkFence`: the one call site of `components/Markdown.tsx` for the markdownFence seam (see markdown-fence.ts). */
import {
  Component,
  useSyncExternalStore,
  type ErrorInfo,
  type ReactNode,
} from "react";

import {
  markdownFenceEpoch,
  onMarkdownFencesChanged,
  renderMarkdownFence,
  type MarkdownFenceContext,
} from "./markdown-fence";

class FenceBoundary extends Component<
  { fallback: ReactNode; children: ReactNode },
  { failed: boolean }
> {
  state = { failed: false };

  static getDerivedStateFromError(): { failed: boolean } {
    return { failed: true };
  }

  componentDidCatch(err: Error, info: ErrorInfo): void {
    console.warn("[markdownFence] a fence renderer threw while rendering:", err, info.componentStack);
  }

  render(): ReactNode {
    return this.state.failed ? this.props.fallback : this.props.children;
  }
}

/** The one call site of `components/Markdown.tsx`: `stock` is the code block drawn without a plugin. */
export function ForkFence({
  lang,
  body,
  open,
  streaming,
  stock,
}: MarkdownFenceContext & { stock: ReactNode }): ReactNode {
  "use no memo"; // reads the module registry; the epoch below is what re-runs it
  useSyncExternalStore(onMarkdownFencesChanged, markdownFenceEpoch, markdownFenceEpoch);
  // An open fence reaches here only from the in-flight tail; once the stream ends it is a plain code block.
  if (open && !streaming) return stock;
  const node = renderMarkdownFence({ lang, body, open, streaming });
  if (node === null) return stock;
  return (
    <FenceBoundary key={`${lang}\u0000${open}\u0000${body}`} fallback={stock}>
      {node}
    </FenceBoundary>
  );
}
