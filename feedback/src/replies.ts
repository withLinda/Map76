// Keep the actual form (including any in-flight request) with its thread.
// Unsent replies stay in memory only, and disappear on a full page reload.
export class ReplyEditors {
  private template?: HTMLFormElement;
  private drafts = new Map<string, HTMLFormElement>();

  forThread(current: HTMLFormElement, id: string): HTMLFormElement {
    if (!this.template) {
      this.template = current.cloneNode(true) as HTMLFormElement;
      this.template.reset();
      return current;
    }
    const previous = current.dataset.parent;
    if (previous && current.querySelector("textarea")?.value) this.drafts.set(previous, current);
    const next = this.drafts.get(id) ?? this.template.cloneNode(true) as HTMLFormElement;
    this.drafts.delete(id);
    current.replaceWith(next);
    return next;
  }
}
