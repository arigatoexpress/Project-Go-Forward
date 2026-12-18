// Vitest setup: extends `expect` with @testing-library/jest-dom matchers
// (toBeInTheDocument, toHaveTextContent, etc.).
import '@testing-library/jest-dom/vitest';

// Node >= 26.15 built-in webstorage regression guard.
//
// Node 26 ships an experimental built-in `localStorage`/`sessionStorage`. In
// 26.15.0 the global is installed even without `--localstorage-file`, as an
// accessor whose value is `undefined` — and because the vitest jsdom
// environment's global IS the jsdom `window`, that inert Node accessor shadows
// jsdom's own storage, so `localStorage` is `undefined` inside every component
// test (178/802 failures, all `.jsx`/jsdom files; pure-`.js` files unaffected).
// The descriptor is `configurable: true`, so we can replace it with a spec-
// shaped in-memory Storage. Guarded by the detection below: on Node 20 (CI)
// and any Node where jsdom's storage survives, `typeof window.localStorage`
// is `'object'` and this block is a no-op.
if (typeof window !== 'undefined' && typeof window.localStorage === 'undefined') {
  class MemoryStorage {
    constructor() {
      this._map = new Map();
    }
    get length() {
      return this._map.size;
    }
    key(index) {
      return [...this._map.keys()][index] ?? null;
    }
    getItem(key) {
      const k = String(key);
      return this._map.has(k) ? this._map.get(k) : null;
    }
    setItem(key, value) {
      this._map.set(String(key), String(value));
    }
    removeItem(key) {
      this._map.delete(String(key));
    }
    clear() {
      this._map.clear();
    }
  }

  const local = new MemoryStorage();
  const session = new MemoryStorage();
  // `window` is the jsdom global here; redefine the inert Node accessor.
  Object.defineProperty(window, 'localStorage', {
    value: local,
    writable: false,
    enumerable: true,
    configurable: true,
  });
  Object.defineProperty(window, 'sessionStorage', {
    value: session,
    writable: false,
    enumerable: true,
    configurable: true,
  });
}
