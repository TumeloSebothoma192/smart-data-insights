import React, { useEffect, useRef, useState } from 'react';
import { Link, useNavigate } from 'react-router-dom';
import { Activity } from 'lucide-react';
import { useAuth } from '../context/AuthContext.jsx';
import api, { analysisAPI, insightsAPI } from '../services/api.js';

/**
 * /demo: creates a private demo account with the sample dataset already in it, analyses it and
 * opens the finished report, so a visitor sees results without three clicks. If the analysis
 * fails, it still lands on the dataset. The API sleeps on free hosting, so it says so while it wakes.
 */
export default function DemoPage() {
  const { demo } = useAuth();
  const navigate = useNavigate();
  const [slow, setSlow] = useState(false);
  const [err, setErr] = useState('');
  const [step, setStep] = useState('account');
  const started = useRef(false);

  useEffect(() => {
    if (started.current) return;
    started.current = true;
    const t = setTimeout(() => setSlow(true), 3000);
    api.get('/health/wake').catch(() => {}); // start waking the ML service while the account is made
    (async () => {
      let data;
      try {
        data = await demo();
      } catch (e) {
        setErr(e?.response?.data?.message || "We couldn't start the demo. Please try again.");
        return;
      } finally {
        clearTimeout(t);
      }
      const id = data?.datasetId;
      if (!id) return navigate('/dashboard/datasets', { replace: true });
      try {
        setStep('analysis');
        await analysisAPI.process(id);
        await insightsAPI.generate(id);
        navigate(`/dashboard/insights/${id}`, { replace: true });
      } catch {
        navigate(`/dashboard/datasets/${id}`, { replace: true });
      }
    })();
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
              {step === 'analysis'
                ? 'Analysing 400 synthetic student records: cleaning, charts, risks and a report.'
                : slow
                  ? 'Waking up the server. On free hosting the first visit can take up to a minute.'
                  : 'Creating a private demo account with a sample dataset. No sign-up needed.'}
            </p>
          </>
        )}
      </div>
    </div>
  );
}
