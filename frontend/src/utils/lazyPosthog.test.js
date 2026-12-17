import { describe, it, expect, beforeEach, vi } from 'vitest';
import { installChunkReloadGuard, CHUNK_RELOAD_KEY } from './lazyPosthog';

function fakeTarget() {
  const handlers = {};
  return {
    location: { reload: vi.fn() },
    addEventListener: (n, h) => { handlers[n] = h; },
    removeEventListener: vi.fn(),
    fire: () => {
      const e = { preventDefault: vi.fn() };
      handlers['vite:preloadError'](e);
      return e;
    },
  };
}

describe('installChunkReloadGuard', () => {
  beforeEach(() => sessionStorage.clear());
  it('reloads once then not again within 60s', () => {
    const t = fakeTarget();
    installChunkReloadGuard(t);
    const e1 = t.fire();
    expect(e1.preventDefault).toHaveBeenCalled();
    expect(t.location.reload).toHaveBeenCalledTimes(1);
    const e2 = t.fire();
    expect(e2.preventDefault).not.toHaveBeenCalled();
    expect(t.location.reload).toHaveBeenCalledTimes(1);
  });
  it('reloads again after the window', () => {
    sessionStorage.setItem(CHUNK_RELOAD_KEY, String(Date.now() - 61000));
    const t = fakeTarget();
    installChunkReloadGuard(t);
    t.fire();
    expect(t.location.reload).toHaveBeenCalledTimes(1);
  });
});
