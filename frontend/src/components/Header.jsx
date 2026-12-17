import { useEffect, useState } from 'react';
import { Link, useLocation, useNavigate } from 'react-router-dom';
import { ArrowLeft, HardDrive, LogIn, WifiOff } from 'lucide-react';
import { getStoredSession } from '../utils/driveApi.js';

export function Header({ online }) {
  const navigate = useNavigate();
  const location = useLocation();
  const [session, setSession] = useState(() => getStoredSession());

  useEffect(() => {
    const sync = () => setSession(getStoredSession());
    window.addEventListener('snippa-auth-change', sync);
    return () => window.removeEventListener('snippa-auth-change', sync);
  }, []);

  const isHome = location.pathname === '/';
  const hasInAppHistory =
    typeof window !== 'undefined' && Number(window.history.state?.idx || 0) > 0;
  const canGoBack = !isHome || hasInAppHistory;

  const handleBack = () => {
    if (hasInAppHistory) {
      navigate(-1);
    } else if (!isHome) {
      navigate('/');
    }
  };

  return (
    <header className="site-header">
      <div className="header-inner">
        <div style={{ display: 'flex', alignItems: 'center', gap: '0.6rem' }}>
          <button
            type="button"
            className="btn btn-sm"
            onClick={handleBack}
            disabled={!canGoBack}
            aria-label="Go back"
            title={canGoBack ? 'Go back' : 'Already at start page'}
          >
            <ArrowLeft size={15} />
            <span>Back</span>
          </button>

          <Link to="/" className="brand" aria-label="SNIPPA home">
            <span className="brand-mark" aria-hidden="true">S</span>
            <span>SNIPPA</span>
          </Link>
        </div>

        <div className="header-actions">
          {!online && (
            <span className="badge badge-danger" role="status">
              <WifiOff size={13} />
              Offline
            </span>
          )}
          <Link to="/drive" className="btn btn-sm">
            <HardDrive size={14} />
            <span>Drive</span>
          </Link>
          {!session?.access_token && location.pathname !== '/auth' && (
            <Link to="/auth" className="btn btn-sm btn-primary">
              <LogIn size={14} />
              <span>Sign in</span>
            </Link>
          )}
        </div>
      </div>
    </header>
  );
}
