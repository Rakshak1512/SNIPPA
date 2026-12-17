import { lazy, Suspense } from 'react';
import { BrowserRouter, Route, Routes } from 'react-router-dom';
import { Header } from './components/Header.jsx';
import { useOnlineStatus } from './hooks/useOnlineStatus.js';
import HomePage from './pages/HomePage.jsx';

export const prefetchPadPage = () => import('./pages/PadPage.jsx');

const PadPage = lazy(() => import('./pages/PadPage.jsx'));
const AuthPage = lazy(() => import('./pages/AuthPage.jsx'));
const DrivePage = lazy(() => import('./pages/DrivePage.jsx'));
const SharePage = lazy(() => import('./pages/SharePage.jsx'));
const NotFoundPage = lazy(() => import('./pages/NotFoundPage.jsx'));

export default function App() {
  const online = useOnlineStatus();

  return (
    <BrowserRouter>
      <div className="app-shell">
        <Header online={online} />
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
        <footer className="site-footer">
          SNIPPA &middot; Ephemeral 24-hour pads &amp; private Supabase Drive
        </footer>
      </div>
    </BrowserRouter>
  );
}
