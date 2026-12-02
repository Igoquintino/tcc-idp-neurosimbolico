export function createReviewMetricsState({
  startedAt = new Date().toISOString(),
  cellsFlagged = 0,
} = {}) {
  return {
    review_started_at: startedAt,
    cells_flagged: Math.max(0, Number(cellsFlagged) || 0),
    cells_confirmed: 0,
    cells_edited: 0,
    keyboard_actions: 0,
    mouse_actions: 0,
  };
}

export function recordInteraction(state, { kind = 'navigate', inputMethod = null } = {}) {
  if (!state) {
    return state;
  }

  const next = { ...state };
  if (inputMethod === 'keyboard') {
    next.keyboard_actions += 1;
  } else if (inputMethod === 'mouse') {
    next.mouse_actions += 1;
  }

  if (kind === 'confirm') {
    next.cells_confirmed += 1;
  } else if (kind === 'edit') {
    next.cells_edited += 1;
  }

  return next;
}

export function finalizeReviewMetrics(state, finishedAt = new Date().toISOString()) {
  const base = state || createReviewMetricsState({ startedAt: finishedAt, cellsFlagged: 0 });
  const startedMs = Date.parse(base.review_started_at);
  const finishedMs = Date.parse(finishedAt);
  const durationMs =
    Number.isFinite(startedMs) && Number.isFinite(finishedMs)
      ? Math.max(0, finishedMs - startedMs)
      : 0;

  const keyboard = base.keyboard_actions || 0;
  const mouse = base.mouse_actions || 0;
  const total = keyboard + mouse;
  const ratio = total > 0 ? Number((keyboard / total).toFixed(4)) : null;

  return {
    review_started_at: base.review_started_at,
    review_finished_at: finishedAt,
    duration_ms: durationMs,
    cells_flagged: base.cells_flagged,
    cells_confirmed: base.cells_confirmed,
    cells_edited: base.cells_edited,
    keyboard_actions: keyboard,
    mouse_actions: mouse,
    keyboard_vs_mouse_ratio: ratio,
  };
}
