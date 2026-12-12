import type { Config } from "tailwindcss";

const config: Config = {
  content: ["./app/**/*.{ts,tsx}", "./components/**/*.{ts,tsx}"],
  theme: {
    extend: {
      colors: {
        ink: "#0b1120",
        panel: "#111a2e",
        line: "#24314a",
        accent: "#f5b544",
      },
      boxShadow: {
        panel: "0 20px 50px -30px rgba(2, 6, 23, 0.9)",
      },
    },
  },
  plugins: [],
};

export default config;
