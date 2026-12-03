/** @type {import('tailwindcss').Config} */
export default {
  content: [
    "./index.html",
    "./src/**/*.{js,ts,jsx,tsx}",
  ],
  darkMode: 'class',
  theme: {
    extend: {
      fontFamily: {
        sans: ['Inter', '-apple-system', 'BlinkMacSystemFont', '"Segoe UI"', 'Roboto', '"Helvetica Neue"', 'sans-serif'],
        mono: ['"JetBrains Mono"', 'ui-monospace', 'SFMono-Regular', 'Menlo', 'Monaco', 'Consolas', 'monospace'],
      },
      colors: {
        brand: {
          DEFAULT: '#6938EF',
          hover: '#5728D8',
          dark: '#7C5CF5',
          soft: '#F3EFFE',
        },
        status: {
          ok: '#1E7B34',
          okSoft: '#E9F7EE',
          okDot: '#34C759',
          warn: '#8A4B00',
          warnSoft: '#FFF6E8',
          warnDot: '#FF9F0A',
          bad: '#C4001A',
          badSoft: '#FFECEE',
          badDot: '#FF3B30',
        },
      },
    },
  },
  plugins: [],
};
