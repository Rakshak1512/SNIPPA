import { useState } from 'react';
import { useNavigate } from 'react-router-dom';
import { ArrowRight, Clock, Lock, Shuffle, Sparkles, Zap } from 'lucide-react';
import { isValidPadSlug, normalizePadInput } from '../utils/format.js';

function makeRandomSlug() {
  const words = ['swift', 'cobalt', 'amber', 'nova', 'pulse', 'zenith', 'prism', 'spark'];
  const adj = words[Math.floor(Math.random() * words.length)];
  const rand = Math.random().toString(36).slice(2, 7);
  return `${adj}-${rand}`;
}

export default function HomePage() {
  const navigate = useNavigate();
  const [rawInput, setRawInput] = useState('');
  const [error, setError] = useState('');

  const handleOpen = (e) => {
    e.preventDefault();
    const slug = normalizePadInput(rawInput);
    if (!isValidPadSlug(slug)) {
      setError('Enter 1–64 letters, numbers, hyphens, or underscores.');
      return;
    }
    setError('');
    navigate(`/${slug}`);
  };

  return (
    <main className="home-main">
      <section className="home-hero">
        <span className="badge badge-accent">
          <Sparkles size={13} aria-hidden="true" />
          No login &middot; Auto-deletes in 24 hours
        </span>

        <h1 className="home-title">Instant notes &amp; files at any URL.</h1>
        <p className="home-subtitle">
          Pick a pad name, share the link or QR code, and sync text, images, and files across
          devices in real time.
        </p>

        <div className="pad-opener-card">
          <form className="pad-opener-form" onSubmit={handleOpen} noValidate>
            <div className="slug-input-wrap">
              <span className="slug-prefix" aria-hidden="true">snippa /</span>
              <input
                type="text"
                className="slug-input"
                value={rawInput}
                onChange={(e) => {
                  setRawInput(e.target.value);
                  if (error) setError('');
                }}
                placeholder="project-notes"
                aria-label="Pad name"
                autoCapitalize="none"
                autoCorrect="off"
                spellCheck={false}
                maxLength={64}
              />
            </div>

            {error && (
              <p style={{ margin: 0, color: 'var(--danger)', fontSize: '0.84rem', textAlign: 'left' }} role="alert">
                {error}
              </p>
            )}

            <div className="opener-actions">
              <button type="submit" className="btn btn-primary">
                <span>Open pad</span>
                <ArrowRight size={16} />
              </button>
              <button
                type="button"
                className="btn"
                onClick={() => navigate(`/${makeRandomSlug()}`)}
              >
                <Shuffle size={15} />
                <span>Random pad</span>
              </button>
            </div>
          </form>

          <p className="home-notice">
            <Lock size={13} aria-hidden="true" />
            <span>
              Anyone who knows a pad name can access an unprotected pad. Add an optional password
              once inside.
            </span>
          </p>
        </div>
      </section>

      <section className="feature-grid" aria-label="Key capabilities">
        <article className="feature-card">
          <div className="feature-icon" aria-hidden="true">
            <Zap size={17} />
          </div>
          <h2>Live sync, zero silent loss</h2>
          <p>
            Changes auto-save as you type and sync live between devices, surfacing conflicts
            instead of silently overwriting edits.
          </p>
        </article>

        <article className="feature-card">
          <div className="feature-icon" aria-hidden="true">
            <Lock size={17} />
          </div>
          <h2>Smart compression &amp; privacy</h2>
          <p>
            Images optimize to WebP with location metadata stripped; text files use lossless gzip,
            and optional passwords use Argon2.
          </p>
        </article>

        <article className="feature-card">
          <div className="feature-icon" aria-hidden="true">
            <Clock size={17} />
          </div>
          <h2>Mandatory 24-hour expiry</h2>
          <p>
            Every pad, note, password, and file expires 24 hours after creation. Editing never
            extends the timer.
          </p>
        </article>
      </section>
    </main>
  );
}
