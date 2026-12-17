import { Component, lazy, Suspense } from 'react';
import { BrowserRouter, Route, Routes } from 'react-router-dom';
import { Header } from './components/Header.jsx';
import { useOnlineStatus } from './hooks/useOnlineStatus.js';
import HomePage from './pages/HomePage.jsx';
import NotFoundPage from './pages/NotFoundPage.jsx';

const PadPage = lazy(() => import('./pages/PadPage.jsx'));
const AuthPage = lazy(() => import('./pages/AuthPage.jsx'));
const DrivePage = lazy(() => import('./pages/DrivePage.jsx'));
const SharePage = lazy(() => import('./pages/SharePage.jsx'));

class PageErrorBoundary extends Component {
  constructor(props) {
    super(props);
    this.state = { error: null };
  }

  static getDerivedStateFromError(error) {
    return { error };
  }

  render() {
    if (this.state.error) {
      return (
        <main className="pad-page">
          <div className="locked-card">
            <h1 style={{ margin: '0 0 0.5rem', fontSize: '1.25rem' }}>Something went wrong</h1>
            <p style={{ color: 'var(--text-secondary)', marginBottom: '1.25rem' }}>
              {this.state.error?.message || 'Unable to render this page.'}
            </p>
            <button
              type="button"
              className="btn btn-primary"
              onClick={() => window.location.reload()}
            >
              Reload page
            </button>
          </div>
        </main>
      );
    }
    return this.props.children;
  }
}

export default function App() {
  const online = useOnlineStatus();

  return (
    <BrowserRouter>
      <div className="app-shell">
        <Header online={online} />
        <PageErrorBoundary>
          <Suspense
            fallback={
              <main className="pad-page">
                <div className="loading-state">Loading...</div>
              </main>
            }
          >
            <Routes>
              <Route path="/" element={<HomePage />} />
              <Route path="/auth" element={<AuthPage />} />
              <Route path="/drive" element={<DrivePage />} />
              <Route path="/s/:token" element={<SharePage />} />
              <Route path="/:slug" element={<PadPage online={online} />} />
              <Route path="*" element={<NotFoundPage />} />
            </Routes>
          </Suspense>
        </PageErrorBoundary>
        <footer className="site-footer">
          SNIPPA &middot; Ephemeral 24-hour pads &amp; private Supabase Drive
        </footer>
      </div>
    </BrowserRouter>
  );
}
