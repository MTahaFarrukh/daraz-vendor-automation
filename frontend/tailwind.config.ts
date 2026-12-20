import type { Config } from "tailwindcss";

const config: Config = {
  content: ["./app/**/*.{ts,tsx}", "./components/**/*.{ts,tsx}"],
  theme: {
    extend: {
      colors: {
        // Premium navy / blue identity
        ink: "#060b1c",
        panel: "#0b1430",
        raised: "#101c3f",
        line: "#1a2a52",
        accent: "#4f8cff",
        evo: "#38bdf8", // external vendor EVO
        sarlz: "#a78bfa", // external vendor SARLZ
        mtf: "#34d399", // personal stock (never a payable)
      },
      fontFamily: {
        sans: [
          "Inter",
          "ui-sans-serif",
          "system-ui",
          "-apple-system",
          "Segoe UI",
          "Roboto",
          "sans-serif",
        ],
      },
      boxShadow: {
        panel: "0 18px 48px -28px rgba(2, 6, 23, 0.95)",
        glow: "0 0 0 1px rgba(79,140,255,0.35), 0 8px 30px -12px rgba(79,140,255,0.5)",
      },
    },
  },
  plugins: [],
};

export default config;
