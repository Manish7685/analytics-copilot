import '@testing-library/jest-dom/vitest'

// jsdom has no layout; the chart container only needs the observer to exist.
class NoResize {
  observe() {}
  unobserve() {}
  disconnect() {}
}
globalThis.ResizeObserver = NoResize as unknown as typeof ResizeObserver
