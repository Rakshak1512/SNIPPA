import { lazy, Suspense } from 'react';
import { BrowserRouter, Route, Routes } from 'react-router-dom';
import { Header } from './components/Header.jsx';
import { useOnlineStatus } from './hooks/useOnlineStatus.js';

const HomePage = lazy(() => import('./pages/HomePage.jsx'));
const PadPage = lazy(() => import('./pages/PadPage.jsx'));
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
            <Route path="/:slug" element={<PadPage online={online} />} />
            <Route path="*" element={<NotFoundPage />} />
          </Routes>
        </Suspense>
        <footer className="site-footer">
          SNIPPA &middot; Ephemeral 24-hour pads &middot; Private encrypted storage &amp; automatic deletion
        </footer>
      </div>
    </BrowserRouter>
  );
}
