# Map76 public feedback

Players can share an idea, report a bug or correct a location at `/feedback/`.
The existing shared service handles storage, spam checks and moderation for
site `map76`. Only the feedback pages use Astro. The Python map stays independent
of the service, including when the board is offline.

## Page and privacy

Add a normal **Feedback** link beside **Field guide**. Keep both labels readable
on a phone. Reuse the mountain logo, green and gold header, serif titles and
system text. **Back to map** links to `/`. Use the suggested introduction, one
main region and the board's own heading. Adapt the shared theme for light and
dark appearances. Preserve the board's keyboard controls and status messages.

The English board uses `astro-feedback-board@0.4.2` with the shared wrapper,
CSS, theme and `confirmSubmissions()` plugin. Keep these sources, their license
and the npm lockfile in `feedback/` in Map76. The client handles categories,
sorting, filters, votes, discussions, team replies, progress, optional nicknames,
anonymous posts, drafts and remembered devices. An incomplete receipt must leave
the draft intact.

Link to a static feedback privacy notice from the board and its forms. Explain
Cloudflare requests and D1 storage, publication after review, the source page,
retention, optional draft and device storage and deletion limits. Do not attach
map state, searches, coordinates or activity history. Do not invent a contact.

## Building and serving

`python -m map76.export` runs a fresh static Astro build in isolation. Accept only
the expected feedback HTML and generated assets. Reject missing, empty, linked
or unexpected files. Include the result under `feedback/` in staging before
checking the whole site's 20,000-file and 25 MiB per-file limits. Build errors
leave the previous site intact. Keep snapshot and output protections in place.

Use Node 24 and `npm ci` in the release build. The tagged checkout supplies
everything needed to produce `dist/feedback/index.html` and its assets. Keep the
existing release selection, tests and separate upload of `dist/`. The production
board uses `https://feedback.withlinda.dev`. No credentials or admin calls belong
in the website.

Flask serves only the validated public feedback files from a separate build.
Local development uses `http://127.0.0.1:8787` with Map76 at
`http://127.0.0.1:8000`. Document local setup, the production Flask build and
how to register the final HTTPS origin in the existing dashboard. A missing
feedback build must not stop the map from starting.

## Acceptance checks

- Use the local dashboard to register the actual origin, require review for
  all submissions and set automatic trust to zero. Use two browser profiles
  to check pending visibility, approval, voting, replies, status, team responses
  and **Your posts**. Check another app's board for isolation in both directions.
- Test failed loads, retries, empty results, incomplete receipts, saved drafts,
  keyboard focus and the privacy links. Check outgoing submissions for map data.
  Capture desktop and mobile screenshots and check both appearances.
- Run the map regression tests and a clean production export. Check page assets,
  navigation, search, pins and entrances. Intercept live feedback requests in
  browser tests against production output. Test that unsafe files and failed
  feedback builds cannot replace the previous export.
- Leave production registration and publication to the owner. The production
  origin is `https://map76.withlinda.dev`. Use the existing latest stable
  `vX.Y.Z` release workflow after registration.
