/** @type {import('tailwindcss').Config} */
export default {
  content: ["./index.html", "./src/**/*.{ts,tsx}"],
  theme: {
    extend: {
      colors: {
        ink: "#1a1a1a",
        paper: "#f7f5f0",
        accent: {
          DEFAULT: "#c0392b",
          soft: "#f0d9d5",
        },
      },
    },
  },
  plugins: [],
};
