/** @type {import('tailwindcss').Config} */
export default {
  content: ['./index.html', './src/**/*.{ts,tsx}'],
  theme: {
    extend: {
      colors: {
        ink: { DEFAULT: '#0f2440', 2: '#3d4f66', 3: '#6b7a8f' },
        sky: { DEFAULT: '#00aeef', 600: '#0090c8', 50: '#e6f6fd', 100: '#cdeefb' },
        paper: { DEFAULT: '#f4f8fb', 2: '#e8eff5' },
        line: '#d8e1ea',
        stamp: '#c8364b',
        ok: '#0a8f2a',
        warn: '#b97800',
      },
      fontFamily: {
        sans: ['Inter', 'system-ui', 'sans-serif'],
        mono: ['"JetBrains Mono"', 'ui-monospace', 'monospace'],
      },
    },
  },
  plugins: [],
}
