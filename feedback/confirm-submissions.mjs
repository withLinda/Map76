// astro-feedback-board 0.4.2 treats unreadable JSON as {}. Check the receipt
// before the form clears its draft, remembers a device or announces success.
// Remove this patch when the upstream client validates SubmitResponse.
export function confirmSubmissions() {
  return {
    name: "confirm-feedback-submissions",
    enforce: "pre",
    transform(code, id) {
      // The development server adds a version query to dependency URLs.
      if (!id.split("?")[0].endsWith("/astro-feedback-board/src/client/feedback.ts")) return;
      const submit = /const data = await api<SubmitResponse>\([^;]+\);/;
      if (!submit.test(code)) this.error("Review the feedback receipt check before upgrading astro-feedback-board.");
      return code.replace(submit, `$&
        if (typeof data?.id !== "string" || !data.id.trim() ||
            (data.status !== "pending" && data.status !== "approved")) {
          throw new Error("Invalid feedback receipt");
        }`);
    },
  };
}
