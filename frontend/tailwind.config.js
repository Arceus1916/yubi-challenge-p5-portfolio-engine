/** @type {import('tailwindcss').Config} */
export default {
  content: ["./index.html", "./src/**/*.{ts,tsx}"],
  theme: {
    extend: {
      colors: {
        // Strict 3-Color Institutional Earth Palette (GEMINI.md Sec. 19.2)
        // Green (#87A96B), Brown (#5A3E2B), Amber (#D5851F) + warm neutral surfaces
        sage: {
          DEFAULT: "#87A96B",
          soft: "#EFF4EA",
          border: "#C9D9BC",
          deep: "#5C7845",
        },
        espresso: {
          DEFAULT: "#5A3E2B",
          dark: "#2E1E14",
          mid: "#7A6353",
          muted: "#9A8778",
          border: "#DFD7CF",
          soft: "#F3EFEA",
          sidebar: "#4A3222",
        },
        amberwarn: {
          DEFAULT: "#D5851F",
          soft: "#FCF3E6",
          border: "#F0D1A6",
          deep: "#9A5B0B",
        },
        canvas: "#FAF8F5",
        panel: "#FFFFFF",
      },
      fontFamily: {
        headline: ['"Plus Jakarta Sans"', "system-ui", "sans-serif"],
        sans: ["Inter", "system-ui", "sans-serif"],
        mono: ['"JetBrains Mono"', "ui-monospace", "monospace"],
      },
    },
  },
  plugins: [],
};
