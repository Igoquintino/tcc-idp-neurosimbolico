import { useCallback, useEffect, useRef, useState } from 'react';
import { Maximize2, ZoomIn, ZoomOut } from 'lucide-react';

const MIN_ZOOM = 0.5;
const MAX_ZOOM = 4;
const ZOOM_STEP = 0.25;
const DEFAULT_IMAGE_SIZE = { width: 800, height: 600 };
const DEFAULT_VIEWPORT_SIZE = { width: 600, height: 450 };

function clampZoom(value) {
  return Math.max(MIN_ZOOM, Math.min(MAX_ZOOM, Math.round(value * 100) / 100));
}

function isValidBbox(bbox) {
  return (
    Array.isArray(bbox) &&
    bbox.length === 4 &&
    bbox.every((coord) => typeof coord === 'number' && Number.isFinite(coord)) &&
    bbox[2] > bbox[0] &&
    bbox[3] > bbox[1]
  );
}

function getEffectiveImageSize(naturalSize, highlightBbox) {
  if (naturalSize && naturalSize.width > 0 && naturalSize.height > 0) {
    return naturalSize;
  }
  if (isValidBbox(highlightBbox)) {
    return {
      width: Math.max(DEFAULT_IMAGE_SIZE.width, highlightBbox[2] + 40),
      height: Math.max(DEFAULT_IMAGE_SIZE.height, highlightBbox[3] + 40),
    };
  }
  return DEFAULT_IMAGE_SIZE;
}

function getViewportDimensions(viewportEl) {
  const width = viewportEl?.clientWidth || 0;
  const height = viewportEl?.clientHeight || 0;
  return {
    width: width > 0 ? width : DEFAULT_VIEWPORT_SIZE.width,
    height: height > 0 ? height : DEFAULT_VIEWPORT_SIZE.height,
  };
}

function getFittedStageSize(imgSize, vpSize) {
  const fitScale = Math.min(vpSize.width / imgSize.width, vpSize.height / imgSize.height);
  return {
    width: imgSize.width * fitScale,
    height: imgSize.height * fitScale,
  };
}

function computeCenteredPan(bbox, imgSize, vpSize, zoomLevel) {
  const stage = getFittedStageSize(imgSize, vpSize);
  const cx = (bbox[0] + bbox[2]) / 2;
  const cy = (bbox[1] + bbox[3]) / 2;
  const sx = (cx / imgSize.width) * stage.width;
  const sy = (cy / imgSize.height) * stage.height;
  return {
    x: vpSize.width / 2 - sx * zoomLevel,
    y: vpSize.height / 2 - sy * zoomLevel,
  };
}

export default function ImageViewer({
  src,
  alt = 'Imagem da ficha digitalizada',
  highlightBbox = null,
  selectedCellId = null,
  onZoom = null,
}) {
  const viewportRef = useRef(null);
  const dragRef = useRef({
    active: false,
    kind: null,
    startX: 0,
    startY: 0,
    originPanX: 0,
    originPanY: 0,
  });

  const [naturalSize, setNaturalSize] = useState(null);
  const [zoom, setZoom] = useState(1);
  const [pan, setPan] = useState(() => {
    if (isValidBbox(highlightBbox)) {
      const initImg = getEffectiveImageSize(null, highlightBbox);
      return computeCenteredPan(highlightBbox, initImg, DEFAULT_VIEWPORT_SIZE, 1);
    }
    return { x: 0, y: 0 };
  });
  const [isDragging, setIsDragging] = useState(false);

  const zoomRef = useRef(zoom);
  zoomRef.current = zoom;
  const panRef = useRef(pan);
  panRef.current = pan;

  const hasBbox = isValidBbox(highlightBbox);
  const bboxX1 = hasBbox ? highlightBbox[0] : null;
  const bboxY1 = hasBbox ? highlightBbox[1] : null;
  const bboxX2 = hasBbox ? highlightBbox[2] : null;
  const bboxY2 = hasBbox ? highlightBbox[3] : null;

  const imgSize = getEffectiveImageSize(naturalSize, highlightBbox);
  const vpSize = getViewportDimensions(viewportRef.current);
  const stageSize = getFittedStageSize(imgSize, vpSize);

  // Reset natural dimensions when image src changes
  useEffect(() => {
    setNaturalSize(null);
  }, [src]);

  // Center viewport automatically on highlightBbox whenever selected bbox or natural image size updates
  useEffect(() => {
    if (bboxX1 === null || bboxY1 === null || bboxX2 === null || bboxY2 === null) {
      return;
    }
    const bbox = [bboxX1, bboxY1, bboxX2, bboxY2];
    const currentImg = getEffectiveImageSize(naturalSize, bbox);
    const currentVp = getViewportDimensions(viewportRef.current);
    setPan(computeCenteredPan(bbox, currentImg, currentVp, zoomRef.current));
  }, [bboxX1, bboxY1, bboxX2, bboxY2, naturalSize]);

  // Global drag listeners for smooth mouse and pointer panning
  useEffect(() => {
    function handleMove(clientX, clientY, kind) {
      const drag = dragRef.current;
      if (!drag.active || drag.kind !== kind) {
        return;
      }
      const dx = clientX - drag.startX;
      const dy = clientY - drag.startY;
      setPan({
        x: drag.originPanX + dx,
        y: drag.originPanY + dy,
      });
    }

    function onWindowPointerMove(event) {
      handleMove(event.clientX, event.clientY, 'pointer');
    }

    function onWindowMouseMove(event) {
      handleMove(event.clientX, event.clientY, 'mouse');
    }

    function stopDrag() {
      if (!dragRef.current.active) {
        return;
      }
      dragRef.current.active = false;
      dragRef.current.kind = null;
      setIsDragging(false);
    }

    window.addEventListener('pointermove', onWindowPointerMove);
    window.addEventListener('mousemove', onWindowMouseMove);
    window.addEventListener('pointerup', stopDrag);
    window.addEventListener('pointercancel', stopDrag);
    window.addEventListener('mouseup', stopDrag);

    return () => {
      window.removeEventListener('pointermove', onWindowPointerMove);
      window.removeEventListener('mousemove', onWindowMouseMove);
      window.removeEventListener('pointerup', stopDrag);
      window.removeEventListener('pointercancel', stopDrag);
      window.removeEventListener('mouseup', stopDrag);
    };
  }, []);

  const applyZoom = useCallback(
    (targetZoom) => {
      const prevZoom = zoomRef.current;
      const nextZoom = clampZoom(targetZoom);
      if (nextZoom === prevZoom) {
        return;
      }

      const currentVp = getViewportDimensions(viewportRef.current);
      const factor = nextZoom / prevZoom;
      const currentPan = panRef.current;

      setPan({
        x: currentVp.width / 2 - (currentVp.width / 2 - currentPan.x) * factor,
        y: currentVp.height / 2 - (currentVp.height / 2 - currentPan.y) * factor,
      });
      setZoom(nextZoom);
      onZoom?.(nextZoom);
    },
    [onZoom]
  );

  function handleResetView() {
    const currentVp = getViewportDimensions(viewportRef.current);
    const currentImg = getEffectiveImageSize(naturalSize, highlightBbox);
    const currentStage = getFittedStageSize(currentImg, currentVp);

    setZoom(1);
    setPan({
      x: (currentVp.width - currentStage.width) / 2,
      y: (currentVp.height - currentStage.height) / 2,
    });
    onZoom?.(1);
  }

  function handlePointerDown(event) {
    if (event.button !== undefined && event.button !== 0) {
      return;
    }
    dragRef.current = {
      active: true,
      kind: 'pointer',
      startX: event.clientX,
      startY: event.clientY,
      originPanX: panRef.current.x,
      originPanY: panRef.current.y,
    };
    setIsDragging(true);
  }

  function handleMouseDown(event) {
    if (dragRef.current.active) {
      return;
    }
    if (event.button !== undefined && event.button !== 0) {
      return;
    }
    dragRef.current = {
      active: true,
      kind: 'mouse',
      startX: event.clientX,
      startY: event.clientY,
      originPanX: panRef.current.x,
      originPanY: panRef.current.y,
    };
    setIsDragging(true);
  }

  function handleWheel(event) {
    const delta = event.deltaY < 0 ? ZOOM_STEP : -ZOOM_STEP;
    applyZoom(zoomRef.current + delta);
  }

  function handleImageLoad(event) {
    const { naturalWidth, naturalHeight } = event.currentTarget;
    if (naturalWidth > 0 && naturalHeight > 0) {
      setNaturalSize({ width: naturalWidth, height: naturalHeight });
    }
  }

  const bboxStyle = hasBbox
    ? {
        left: `${(bboxX1 / imgSize.width) * 100}%`,
        top: `${(bboxY1 / imgSize.height) * 100}%`,
        width: `${((bboxX2 - bboxX1) / imgSize.width) * 100}%`,
        height: `${((bboxY2 - bboxY1) / imgSize.height) * 100}%`,
      }
    : null;

  return (
    <section className="image-viewer" aria-label="Visualizador da ficha digitalizada">
      <div className="image-viewer-toolbar">
        <div className="image-viewer-controls" role="group" aria-label="Controles de zoom">
          <button
            type="button"
            className="btn btn-secondary btn-compact"
            aria-label="Diminuir zoom"
            disabled={zoom <= MIN_ZOOM}
            onClick={() => applyZoom(zoom - ZOOM_STEP)}
          >
            <ZoomOut size={16} aria-hidden="true" />
          </button>
          <span className="image-viewer-zoom-readout tabular-num">
            {Math.round(zoom * 100)}%
          </span>
          <button
            type="button"
            className="btn btn-secondary btn-compact"
            aria-label="Aumentar zoom"
            disabled={zoom >= MAX_ZOOM}
            onClick={() => applyZoom(zoom + ZOOM_STEP)}
          >
            <ZoomIn size={16} aria-hidden="true" />
          </button>
          <button
            type="button"
            className="btn btn-secondary btn-compact"
            onClick={handleResetView}
          >
            <Maximize2 size={16} aria-hidden="true" />
            <span>Ajustar imagem</span>
          </button>
        </div>

        {selectedCellId && (
          <span className="image-viewer-selection tabular-num">
            Célula: {selectedCellId}
          </span>
        )}
      </div>

      <div
        ref={viewportRef}
        data-testid="image-viewer-viewport"
        className={`image-viewer-viewport${isDragging ? ' is-dragging' : ''}`}
        onPointerDown={handlePointerDown}
        onMouseDown={handleMouseDown}
        onWheel={handleWheel}
      >
        <div
          data-testid="image-viewer-stage"
          data-zoom={zoom}
          data-pan-x={Math.round(pan.x)}
          data-pan-y={Math.round(pan.y)}
          className="image-viewer-stage"
          style={{
            width: `${stageSize.width}px`,
            height: `${stageSize.height}px`,
            transform: `translate(${pan.x}px, ${pan.y}px) scale(${zoom})`,
            transformOrigin: '0 0',
          }}
        >
          <img
            src={src}
            alt={alt}
            className="image-viewer-img"
            draggable={false}
            onLoad={handleImageLoad}
          />

          {bboxStyle && (
            <div
              data-testid="bbox-highlight"
              className="bbox-highlight"
              style={bboxStyle}
              aria-hidden="true"
            />
          )}
        </div>
      </div>
    </section>
  );
}
