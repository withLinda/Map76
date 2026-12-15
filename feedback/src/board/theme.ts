// Map76 uses Everforest Light Medium and Dark Hard Deep on the board and privacy page.
// Colorizer's Deep setting scales only background colors to 32% in linear sRGB.
export const feedbackTheme = /* css */ `
  .feedback-theme {
    color-scheme: light dark;
    --canvas: light-dark(#fdf6e3, #13171a);
    --panel: light-dark(#f4f0d9, #171e20);
    --inset: light-dark(#efebd4, #0d1012);
    --ink: light-dark(#232a2e, #d3c6aa);
    --secondary: light-dark(#505e64, #9da9a0);
    --line: light-dark(#dcd7c6, #282d30);
    --control: light-dark(#747d71, #7a8478);
    --link: light-dark(#195f79, #7fbbb3);
    --focus: var(--link);
    --primary: light-dark(#f57d26, #e69875);
    --on-primary: #1e2326;
    --primary-hover: color-mix(in srgb, var(--primary) 90%, white);
    --primary-pressed: color-mix(in srgb, var(--primary) 94%, black);
    --success: light-dark(#23633f, #83c092);
    --success-bg: light-dark(#f0f1d2, #202723);
    --warning: light-dark(#774a13, #dbbc7f);
    --danger: light-dark(#92352a, #e67e80);
    --danger-bg: light-dark(#fde3da, #281f23);
    --title-font: Charter, "Bitstream Charter", Georgia, serif;
    --action-height: max(44px, 2.75rem);
    --radius: .625rem;
  }
`;
