import { useState } from 'react';
import { useNavigate } from 'react-router-dom';
import { KeyRound, Lock, Mail, UserPlus } from 'lucide-react';
import { authApi } from '../utils/driveApi.js';

export default function AuthPage() {
  const navigate = useNavigate();
  const [mode, setMode] = useState('login'); // 'login' | 'signup'
  const [email, setEmail] = useState('');
  const [password, setPassword] = useState('');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const [notice, setNotice] = useState('');

  const handleSubmit = async (e) => {
    e.preventDefault();
    setError('');
    setNotice('');
    setBusy(true);
    try {
      if (mode === 'signup') {
        const res = await authApi.signup(email, password);
        if (res.confirmation_required) {
          setNotice('Account created! Check your email to confirm, then sign in.');
          setMode('login');
        } else {
          navigate('/drive');
        }
      } else {
        await authApi.login(email, password);
        navigate('/drive');
      }
    } catch (err) {
      setError(err.message || 'Authentication failed.');
    } finally {
      setBusy(false);
    }
  };

  return (
    <main className="pad-page">
      <div className="locked-card" style={{ maxWidth: 440, textAlign: 'left' }}>
        <div style={{ display: 'flex', alignItems: 'center', gap: '0.65rem', marginBottom: '0.75rem' }}>
          <div style={{ padding: '0.6rem', borderRadius: 12, background: 'var(--accent-soft)', color: 'var(--accent)' }}>
            {mode === 'login' ? <KeyRound size={20} /> : <UserPlus size={20} />}
          </div>
          <div>
            <h1 style={{ margin: 0, fontSize: '1.2rem' }}>
              {mode === 'login' ? 'Sign in to SNIPPA Drive' : 'Create SNIPPA Account'}
            </h1>
            <p style={{ margin: 0, fontSize: '0.84rem', color: 'var(--text-secondary)' }}>
              Private cloud storage, folders, snippets, and secure shares
            </p>
          </div>
        </div>

        <form onSubmit={handleSubmit}>
          <div className="field">
            <label htmlFor="auth-email">Email address</label>
            <div className="slug-input-wrap" style={{ minHeight: 42, padding: '0 0.7rem' }}>
              <Mail size={15} color="var(--text-muted)" style={{ marginRight: '0.5rem' }} />
              <input
                id="auth-email"
                type="email"
                className="slug-input"
                style={{ fontFamily: 'var(--font-sans)', fontSize: '0.93rem' }}
                value={email}
                onChange={(e) => setEmail(e.target.value)}
                placeholder="you@example.com"
                required
                autoComplete="email"
              />
            </div>
          </div>

          <div className="field">
            <label htmlFor="auth-password">Password (min 6 characters)</label>
            <div className="slug-input-wrap" style={{ minHeight: 42, padding: '0 0.7rem' }}>
              <Lock size={15} color="var(--text-muted)" style={{ marginRight: '0.5rem' }} />
              <input
                id="auth-password"
                type="password"
                className="slug-input"
                style={{ fontFamily: 'var(--font-sans)', fontSize: '0.93rem' }}
                value={password}
                onChange={(e) => setPassword(e.target.value)}
                minLength={6}
                maxLength={128}
                required
                autoComplete={mode === 'login' ? 'current-password' : 'new-password'}
              />
            </div>
          </div>

          {error && (
            <p style={{ color: 'var(--danger)', fontSize: '0.85rem', margin: '0 0 0.75rem' }} role="alert">
              {error}
            </p>
          )}
          {notice && (
            <p style={{ color: 'var(--success)', fontSize: '0.85rem', margin: '0 0 0.75rem' }} role="status">
              {notice}
            </p>
          )}

          <button type="submit" className="btn btn-primary" style={{ width: '100%' }} disabled={busy}>
            {busy ? 'Please wait...' : mode === 'login' ? 'Sign in' : 'Create account'}
          </button>
        </form>

        <div style={{ marginTop: '1rem', paddingTop: '0.85rem', borderTop: '1px solid var(--border)', textAlign: 'center', fontSize: '0.86rem', color: 'var(--text-secondary)' }}>
          {mode === 'login' ? (
            <>
              New to SNIPPA Drive?{' '}
              <button
                type="button"
                className="btn btn-ghost btn-sm"
                style={{ color: 'var(--accent)', padding: '0.2rem 0.4rem' }}
                onClick={() => {
                  setMode('signup');
                  setError('');
                  setNotice('');
                }}
              >
                Create an account
              </button>
            </>
          ) : (
            <>
              Already have an account?{' '}
              <button
                type="button"
                className="btn btn-ghost btn-sm"
                style={{ color: 'var(--accent)', padding: '0.2rem 0.4rem' }}
                onClick={() => {
                  setMode('login');
                  setError('');
                  setNotice('');
                }}
              >
                Sign in
              </button>
            </>
          )}
        </div>
      </div>
    </main>
  );
}
