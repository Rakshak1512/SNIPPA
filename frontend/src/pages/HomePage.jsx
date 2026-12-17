import { useState } from 'react';
import { useNavigate } from 'react-router-dom';
import { ArrowRight, Lock, Sparkles } from 'lucide-react';
import { isValidPadSlug, normalizePadInput } from '../utils/format.js';

const prefetchPadPage = () => import('./PadPage.jsx');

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
      <section className="home-minimal">
        <span className="badge badge-accent">
          <Sparkles size={13} aria-hidden="true" />
          No login &middot; Auto-deletes in 24h
        </span>

        <h1 className="home-title">Instant notes &amp; files.</h1>
        <p className="home-subtitle">
          Enter any pad name to write, compress, and share files across devices. Everything deletes
          automatically after 24 hours.
        </p>

        <div className="pad-opener-card">
          <form className="pad-opener-form" onSubmit={handleOpen} noValidate>
            <div className="slug-dock">
              <div className="slug-input-wrap">
                <span className="slug-prefix" aria-hidden="true">snippa /</span>
                <input
                  type="text"
                  className="slug-input"
                  value={rawInput}
                  onFocus={() => {
                    prefetchPadPage();
                  }}
                  onChange={(e) => {
                    prefetchPadPage();
                    setRawInput(e.target.value);
                    if (error) setError('');
                  }}
                  placeholder="project-notes"
                  aria-label="Pad name"
                  autoCapitalize="none"
                  autoCorrect="off"
                  spellCheck={false}
                  maxLength={64}
                  autoFocus
                />
              </div>
              <button type="submit" className="btn btn-primary slug-submit-btn">
                <span>Open pad</span>
                <ArrowRight size={16} />
              </button>
            </div>

            {error && (
              <p style={{ margin: 0, color: 'var(--danger)', fontSize: '0.84rem', textAlign: 'left' }} role="alert">
                {error}
              </p>
            )}
          </form>

          <p className="home-notice">
            <Lock size={13} aria-hidden="true" />
            <span>Anyone with the pad name can view it unless protected with a password.</span>
          </p>
        </div>
      </section>
    </main>
  );
}
