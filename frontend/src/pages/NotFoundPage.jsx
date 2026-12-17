import { Link } from 'react-router-dom';

export default function NotFoundPage() {
  return (
    <main className="pad-page">
      <div className="locked-card">
        <h1 style={{ margin: '0 0 0.5rem', fontSize: '1.3rem' }}>Page not found</h1>
        <p style={{ color: 'var(--text-secondary)', marginBottom: '1.25rem' }}>
          Use a single-segment path like <code>/my-pad</code> to open or create a pad.
        </p>
        <Link to="/" className="btn btn-primary">
          Back to SNIPPA
        </Link>
      </div>
    </main>
  );
}
