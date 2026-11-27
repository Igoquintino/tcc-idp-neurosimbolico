import { useCallback, useEffect, useRef, useState } from 'react';

import { getJob } from '../api/client.js';

const ACTIVE_STATUSES = new Set(['queued', 'processing']);

export function useJobPolling(jobId, options = {}) {
  const {
    initialIntervalMs = 1500,
    maxIntervalMs = 5000,
    backoffFactor = 1.5,
  } = options;

  const [job, setJob] = useState(null);
  const [loading, setLoading] = useState(Boolean(jobId));
  const [error, setError] = useState(null);
  const [retryCount, setRetryCount] = useState(0);
  const prevJobIdRef = useRef(jobId);

  const retry = useCallback(() => {
    setRetryCount((count) => count + 1);
  }, []);

  useEffect(() => {
    if (prevJobIdRef.current !== jobId) {
      prevJobIdRef.current = jobId;
      setJob(null);
    }

    setError(null);

    if (!jobId) {
      setLoading(false);
      return undefined;
    }

    let cancelled = false;
    let timeoutId = null;
    let currentIntervalMs = Math.max(50, initialIntervalMs);

    setLoading(true);

    async function poll() {
      try {
        const nextJob = await getJob(jobId);
        if (cancelled) {
          return;
        }
        setJob(nextJob);
        setError(null);
        setLoading(false);

        if (nextJob && ACTIVE_STATUSES.has(nextJob.status)) {
          const delay = currentIntervalMs;
          currentIntervalMs = Math.min(
            maxIntervalMs,
            Math.round(currentIntervalMs * backoffFactor)
          );
          timeoutId = setTimeout(poll, delay);
        }
      } catch (err) {
        if (cancelled) {
          return;
        }
        setError(err);
        setLoading(false);
      }
    }

    poll();

    return () => {
      cancelled = true;
      if (timeoutId !== null) {
        clearTimeout(timeoutId);
      }
    };
  }, [jobId, initialIntervalMs, maxIntervalMs, backoffFactor, retryCount]);

  return { job, loading, error, retry, setJob };
}

export default useJobPolling;
