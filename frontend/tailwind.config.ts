import type { Config } from "tailwindcss";

const config: Config = {
  content: ["./src/**/*.{js,ts,jsx,tsx,mdx}"],
  theme: {
    extend: {
      colors: {
        ink: "#14251f",
        forest: "#1d5945",
        mint: "#e6f4eb",
        canvas: "#f6f8f6",
      },
      boxShadow: {
        soft: "0 12px 32px rgba(28, 54, 43, 0.06)",
      },
    },
  },
  plugins: [],
};

export default config;
