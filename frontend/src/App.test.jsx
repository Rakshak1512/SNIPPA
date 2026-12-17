import { describe, expect, it, vi, beforeEach } from 'vitest';
import { act } from 'react';
import { createRoot } from 'react-dom/client';
import App from './App.jsx';

describe('App routes smoke test', () => {
  beforeEach(() => {
    globalThis.IS_REACT_ACT_ENVIRONMENT = true;
    globalThis.fetch = vi.fn(() =>
      Promise.resolve(
        new Response(
          JSON.stringify({
            slug: 'test-pad',
            protected: false,
            unlocked: true,
            content: 'hello',
            version: 1,
            created_at: new Date().toISOString(),
            updated_at: new Date().toISOString(),
            expires_at: new Date(Date.now() + 86400000).toISOString(),
            used_bytes: 0,
            file_count: 0,
            max_pad_bytes: 52428800,
            max_file_bytes: 10485760,
          }),
          { status: 200, headers: { 'Content-Type': 'application/json' } }
        )
      )
    );
  });

  async function renderPath(path) {
    window.history.pushState({}, '', path);
    const container = document.createElement('div');
    document.body.appendChild(container);
    const root = createRoot(container);
    await act(async () => {
      root.render(<App />);
    });
    for (let i = 0; i < 40; i += 1) {
      const txt = container.textContent || '';
      if (!txt.includes('Loading...') && !txt.includes('Opening pad')) break;
      await act(async () => {
        await new Promise((r) => setTimeout(r, 40));
      });
    }
    const text = container.textContent || '';
    await act(async () => {
      root.unmount();
    });
    container.remove();
    return text;
  }

  it('renders HomePage on / without blank screen', async () => {
    const text = await renderPath('/');
    expect(text).toContain('SNIPPA');
    expect(text).toContain('Instant notes & files.');
    expect(text).toContain('Open pad');
  });

  it('renders PadPage on /test-pad without blank screen', async () => {
    const text = await renderPath('/test-pad');
    expect(text).toContain('SNIPPA');
    expect(text).toContain('test-pad');
    expect(text).not.toContain('Something went wrong');
  });

  it('renders AuthPage, DrivePage, SharePage, and NotFoundPage without blank screen', async () => {
    const authText = await renderPath('/auth');
    expect(authText).toContain('Sign in to SNIPPA Drive');
    expect(authText).not.toContain('Something went wrong');

    const driveText = await renderPath('/drive');
    expect(driveText).toContain('SNIPPA');
    expect(driveText).not.toContain('Something went wrong');

    const shareText = await renderPath('/s/sample-token');
    expect(shareText).toContain('SNIPPA');
    expect(shareText).not.toContain('Something went wrong');

    const notFoundText = await renderPath('/unknown/nested/path');
    expect(notFoundText).toContain('Page not found');
  });

  it('navigates cleanly when clicking Back button from /test-pad, /auth, /s/token, and /unknown/nested', async () => {
    for (const startPath of ['/test-pad', '/auth', '/s/sample-token', '/unknown/nested/path']) {
      window.history.replaceState({}, '', startPath);
      const container = document.createElement('div');
      document.body.appendChild(container);
      const root = createRoot(container);
      await act(async () => {
        root.render(<App />);
      });
      for (let i = 0; i < 40; i += 1) {
        const txt = container.textContent || '';
        if (!txt.includes('Loading...') && !txt.includes('Opening pad')) break;
        await act(async () => {
          await new Promise((r) => setTimeout(r, 30));
        });
      }

      const backBtn = container.querySelector('button[aria-label="Go back"]');
      expect(backBtn).not.toBeNull();
      expect(backBtn.disabled).toBe(false);

      await act(async () => {
        backBtn.click();
        await new Promise((r) => setTimeout(r, 40));
      });
      expect(window.location.pathname).toBe('/');
      expect(container.textContent).toContain('Instant notes & files.');

      await act(async () => {
        root.unmount();
      });
      container.remove();
    }
  });
});
