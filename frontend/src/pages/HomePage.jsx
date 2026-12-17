import { useState } from 'react';
import { useNavigate } from 'react-router-dom';
import { ArrowRight, Clock, FileArchive, Lock, Sparkles, Wifi } from 'lucide-react';
import { isValidPadSlug, normalizePadInput } from '../utils/format.js';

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
      <div className="home-stage">
        <section className="home-intro">
          <span className="badge badge-accent">
            <Sparkles size={13} aria-hidden="true" />
            Zero accounts &middot; Self-destructs in 24h
          </span>

          <h1 className="home-title">Instant workspace at any URL.</h1>
          <p className="home-subtitle">
            Type any path to spin up a live pad for notes, images, folders, and ZIP archives. Syncs
            across devices and vanishes permanently after 24 hours.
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
              <span>
                Anyone who knows a pad name can open an unprotected pad. Lock anytime with Argon2.
              </span>
            </p>
          </div>
        </section>

        <aside className="home-showcase" aria-hidden="true">
          <div className="showcase-window">
            <div className="showcase-topbar">
              <div className="showcase-dots">
                <span />
                <span />
                <span />
              </div>
              <span className="showcase-url">
                <span>/</span>sprint-handoff
              </span>
              <span className="badge badge-success" style={{ padding: '0.14rem 0.5rem', fontSize: '0.7rem' }}>
                <span className="pulse-dot" />
                Live
              </span>
            </div>

            <div className="showcase-meta">
              <span className="badge" style={{ fontSize: '0.7rem' }}>
                <Clock size={11} />
                23h 59m remaining
              </span>
              <span className="badge badge-accent" style={{ fontSize: '0.7rem' }}>
                <Lock size={11} />
                Argon2 Ready
              </span>
            </div>

            <div className="showcase-editor">
              <div className="showcase-line">
                <span className="showcase-ln">01</span>
                <span className="showcase-code"># Release checklist — evening build</span>
              </div>
              <div className="showcase-line">
                <span className="showcase-ln">02</span>
                <span>Paste screenshots, raw notes, or drop folders.</span>
              </div>
              <div className="showcase-line">
                <span className="showcase-ln">03</span>
                <span>Conflict-safe sync across open tabs &amp; devices.</span>
              </div>
            </div>

            <div className="showcase-files">
              <div className="showcase-file-row">
                <FileArchive size={15} color="var(--warning)" />
                <span className="showcase-file-name">release-assets.zip</span>
                <span className="badge badge-success" style={{ fontSize: '0.68rem', padding: '0.1rem 0.42rem' }}>
                  4.8 MB &rarr; 1.6 MB (-67%)
                </span>
              </div>
              <div className="showcase-file-row">
                <Wifi size={15} color="var(--accent-hover)" />
                <span className="showcase-file-name">mockup-preview.webp</span>
                <span className="badge badge-success" style={{ fontSize: '0.68rem', padding: '0.1rem 0.42rem' }}>
                  2.1 MB &rarr; 390 KB (-81%)
                </span>
              </div>
            </div>
          </div>
        </aside>
      </div>

      <section className="spec-strip" aria-label="Core guarantees">
        <div className="spec-item">
          <span className="spec-num">01</span>
          <div>
            <h2>Real-time, zero silent loss</h2>
            <p>Auto-saves while typing and surfaces concurrent edits instead of overwriting them.</p>
          </div>
        </div>
        <div className="spec-item">
          <span className="spec-num">02</span>
          <div>
            <h2>Automatic optimization</h2>
            <p>WebP image shrinking, EXIF location stripping, lossless gzip, and instant folder zipping.</p>
          </div>
        </div>
        <div className="spec-item">
          <span className="spec-num">03</span>
          <div>
            <h2>Strict 24-hour burn</h2>
            <p>Pads, notes, passwords, and private bucket files auto-delete 24 hours after creation.</p>
          </div>
        </div>
      </section>
    </main>
  );
}
