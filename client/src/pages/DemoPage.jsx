import React, { useEffect, useRef, useState } from 'react';
import { Link, useNavigate } from 'react-router-dom';
import { Activity } from 'lucide-react';
import { useAuth } from '../context/AuthContext.jsx';

/**
 * /demo: creates a private demo account with the sample dataset already in it and
 * opens the dataset list. The API sleeps on free hosting, so it says so while it wakes.
 */
export default function DemoPage() {
  const { demo } = useAuth();
  const navigate = useNavigate();
  const [slow, setSlow] = useState(false);
  const [err, setErr] = useState('');
  const started = useRef(false);

  useEffect(() => {
    if (started.current) return;
    started.current = true;
    const t = setTimeout(() => setSlow(true), 3000);
    demo()
      .then(() => navigate('/dashboard/datasets', { replace: true }))
      .catch((e) => setErr(e?.response?.data?.message || "We couldn't start the demo. Please try again."))
      .finally(() => clearTimeout(t));
    return () => clearTimeout(t);
  }, [demo, navigate]);

  return (
    <div className="min-h-screen grid place-items-center p-6">
      <div className="glass-card p-8 max-w-md text-center space-y-4" aria-busy={!err}>
        <Activity className="text-cyan mx-auto" size={36} />
        {err ? (
          <>
            <h1 className="text-2xl font-black">The demo didn't start</h1>
            <p className="text-white/60">{err}</p>
            <div className="flex gap-3 justify-center">
              <button className="btn-primary" onClick={() => window.location.reload()}>Try again</button>
              <Link className="btn-ghost" to="/register">Create an account</Link>
            </div>
          </>
        ) : (
          <>
            <h1 className="text-2xl font-black">Opening the demo…</h1>
            <p className="text-white/60" role="status">
              {slow
                ? 'Waking up the server. On free hosting the first visit can take up to a minute.'
                : 'Creating a private demo account with a sample dataset. No sign-up needed.'}
            </p>
          </>
        )}
      </div>
    </div>
  );
}
