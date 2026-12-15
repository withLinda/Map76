// Narrow compatibility fixes for astro-feedback-board 0.4.2. Check both the
// dev server and static output before upgrading or removing these guards.
import { fileURLToPath } from "node:url";

const replies = fileURLToPath(new URL("./src/replies.ts", import.meta.url));

export function protectBoard() {
  return {
    name: "map76-protect-board",
    enforce: "pre",
    transform(code, id) {
      const path = id.split("?")[0];
      function patch(before, after) {
        if (!code.includes(before)) throw new Error(`Review Map76 feedback compatibility: ${path}`);
        code = code.replace(before, after);
      }
      if (path.endsWith("/astro-feedback-board/src/client/feedback.ts")) {
        // Show the forms only after the delegated submit listener is installed.
        patch('document.addEventListener("input",', `document.documentElement.dataset.feedbackReady = "";
          document.addEventListener("input",`);
        patch("function syncRemembered(", "export function syncRemembered(");
        return code;
      }
      if (!path.endsWith("/astro-feedback-board/src/client/board.ts")) return;

      patch("class Board {", `import { ReplyEditors } from ${JSON.stringify(replies)};
        import { syncRemembered } from "./feedback";
        class Board {
          private editors = new ReplyEditors();
          private threadRequest = 0;`);
      patch("this.listView.hidden = true;", `if (location.hash !== "#afb-" + id) return;
        const request = ++this.threadRequest;
        this.listView.hidden = true;`);
      patch("this.replyForm.dataset.parent = id;", `this.replyForm = this.editors.forThread(this.replyForm, id);
        syncRemembered(this.replyForm);
        this.replyForm.dataset.parent = id;`);
      // Mirror the package's listRequest guard on both thread response paths.
      for (const assignment of ["postBox.dataset.id = id;", 'postBox.dataset.id = "";']) {
        patch(assignment, `if (request !== this.threadRequest || location.hash !== "#afb-" + id) return;
          ${assignment}`);
      }
      return code;
    },
  };
}
