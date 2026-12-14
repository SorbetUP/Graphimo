import { byhandNode, bindByhandKeys } from './byhand.js';
import { icon, routeWireAroundBoxes, sampleWireGeometry, edgePath } from './appearance.js';
import { request } from './api.js';
import { byId as $, element as el, ask } from './dom.js';
import { assignByhandVerticalPositions, inputPortSide, outputPortSide } from './meta_layout.js';
// A MetaBlock layer is read by its family, the way a paper figure is read:
// linear, convolution, normalization, activation, attention, embedding,
// regularization, operation, input/output and composed blocks each own a
// colour. The colour lives in the inner band and the veil of the card.
const META_FAMILIES = {
    linear: 'linear', matmul: 'linear',
    conv: 'conv', convolution: 'conv',
    norm: 'norm', layernorm: 'norm', rmsnorm: 'norm', rms_norm: 'norm',
    relu: 'activation', gelu: 'activation', silu: 'activation', softmax: 'activation',
    custom_activation: 'activation',
    custom_layer: 'linear',
    attention: 'attention',
    embedding: 'embedding',
    dropout: 'regularization',
    add: 'operation', multiply: 'operation', scale: 'operation', concatenate: 'operation',
    concat: 'operation', reshape: 'operation', transpose: 'operation', slice: 'operation',
    flatten: 'operation', unflatten: 'operation', split_heads: 'operation',
    merge_heads: 'operation', rope: 'operation', causal_mask: 'operation',
    cross_entropy: 'operation',
    input: 'io', output: 'io',
    group_instance: 'composite',
};
const META_FAMILY_LABELS = [
    ['linear', 'linear'], ['conv', 'convolution'], ['norm', 'normalization'],
    ['activation', 'activation'], ['attention', 'attention'], ['embedding', 'embedding'],
    ['regularization', 'regularization'], ['operation', 'operation'],
    ['io', 'input · output'], ['composite', 'composed block'],
];
function metaFamily(kind) {
    return META_FAMILIES[kind] || 'operation';
}
const META_OP_SYMBOLS = { add: '+', multiply: '⊙', scale: '×' };
const META_ACTIVATION_LABELS = { silu: 'σ · SiLU', gelu: 'GELU', relu: 'ReLU', softmax: 'Softmax' };
const META_PALETTE_LABELS = {
    input: 'Input',
    output: 'Output',
    linear: 'Linear',
    embedding: 'Embedding',
    norm: 'LayerNorm',
    layernorm: 'LayerNorm',
    rmsnorm: 'RMSNorm',
    rms_norm: 'RMSNorm',
    dropout: 'Dropout',
    relu: 'ReLU',
    gelu: 'GELU',
    silu: 'SiLU',
    softmax: 'Softmax',
    reshape: 'Reshape',
    transpose: 'Transpose',
    flatten: 'Flatten',
    unflatten: 'Unflatten',
    split_heads: 'Split Heads',
    merge_heads: 'Merge Heads',
    concat: 'Concat',
    concatenate: 'Concat',
    add: 'Add',
    multiply: 'Multiply',
    scale: 'Scale',
    matmul: 'MatMul',
    rope: 'RoPE',
    causal_mask: 'Causal Mask',
    cross_entropy: 'Cross Entropy',
    custom_activation: 'Custom Activation',
    custom_layer: 'Custom Layer',
};
function paletteLabel(kind) {
    if (META_PALETTE_LABELS[kind])
        return META_PALETTE_LABELS[kind];
    return String(kind || '')
        .split('_')
        .filter(Boolean)
        .map(part => part.charAt(0).toUpperCase() + part.slice(1))
        .join(' ');
}
const PY_KEYWORDS = new Set([
    'import', 'from', 'as', 'class', 'def', 'return', 'self', 'super',
    'True', 'False', 'None', 'if', 'elif', 'else', 'for', 'in', 'not',
    'and', 'or', 'with', 'pass', 'raise', 'lambda',
]);
const PYTORCH_SYMBOLS = new Set([
    'nn', 'torch', 'F', 'Linear', 'RMSNorm', 'LayerNorm', 'Embedding',
    'Dropout', 'Module', 'Sequential', 'ModuleList', 'Parameter',
    'SiLU', 'GELU', 'ReLU', 'Softmax', 'Tensor',
]);
const PY_TOKEN_RE = /#.*$|f?r?b?(?:"(?:\\.|[^"\\])*"|'(?:\\.|[^'\\])*')|\b\d+(?:\.\d+)?(?:e[+-]?\d+)?\b|\b[A-Za-z_][A-Za-z0-9_]*\b/g;
function highlightPythonLine(line, container) {
    if (!line) {
        container.append(document.createTextNode(' '));
        return;
    }
    let lastIndex = 0;
    PY_TOKEN_RE.lastIndex = 0;
    for (const match of line.matchAll(PY_TOKEN_RE)) {
        if (match.index > lastIndex)
            container.append(document.createTextNode(line.slice(lastIndex, match.index)));
        const token = match[0];
        if (token.startsWith('#'))
            container.append(el('span', 'tok-com', token));
        else if (token.startsWith('"') || token.startsWith("'") || /^[frb]+["']/.test(token))
            container.append(el('span', 'tok-str', token));
        else if (/^\d/.test(token))
            container.append(el('span', 'tok-num', token));
        else if (PY_KEYWORDS.has(token))
            container.append(el('span', 'tok-kw', token));
        else if (PYTORCH_SYMBOLS.has(token))
            container.append(el('span', 'tok-cls', token));
        else
            container.append(document.createTextNode(token));
        lastIndex = match.index + token.length;
    }
    if (lastIndex < line.length)
        container.append(document.createTextNode(line.slice(lastIndex)));
}
function metaNodeType(element) {
    if (element.group_id || element.kind === 'group_instance') return 'composite';
    const kind = element.kind;
    if (kind === 'input' || kind === 'output') return 'io';
    if (kind === 'linear' || kind === 'matmul' || kind === 'embedding' || kind === 'custom_layer') return 'linear';
    if (kind === 'norm' || kind === 'layernorm' || kind === 'rmsnorm' || kind === 'rms_norm') return 'norm';
    if (kind === 'relu' || kind === 'gelu' || kind === 'silu' || kind === 'softmax' || kind === 'custom_activation') return 'activation';
    if (kind === 'add' || kind === 'multiply' || kind === 'scale') return 'op';
    return 'default';
}
function elementParam(element, key) {
    if (element.params && element.params[key] !== undefined && element.params[key] !== null)
        return element.params[key];
    const found = (element.parameters || []).find(p => p.name === key);
    return found ? found.value : undefined;
}
function layerDimsSummary(element) {
    if (element.kind === 'linear') {
        const inF = elementParam(element, 'in_features');
        const outF = elementParam(element, 'out_features');
        if (inF !== undefined && outF !== undefined) return `${inF} \u2192 ${outF}`;
    }
    else if (element.kind === 'embedding') {
        const numE = elementParam(element, 'num_embeddings');
        const dim = elementParam(element, 'embedding_dim');
        if (numE !== undefined && dim !== undefined) return `${numE} \u00d7 ${dim}`;
    }
    else if (element.kind === 'norm' || element.kind === 'layernorm' || element.kind === 'rmsnorm' || element.kind === 'rms_norm') {
        const ns = elementParam(element, 'normalized_shape');
        if (ns !== undefined && ns !== null)
            return 'd=' + (Array.isArray(ns) ? ns.join('\u00d7') : String(ns));
    }
    else if (element.kind === 'custom_activation') {
        const expr = elementParam(element, 'expression');
        if (expr) return String(expr);
    }
    else if (element.kind === 'custom_layer') {
        const initCode = elementParam(element, 'init_code');
        if (initCode) return String(initCode);
    }
    return '';
}
function computeElementParamCount(e) {
    if (!e)
        return 0;
    const repeat = Math.max(1, Number(e.repeat) || 1);
    if (e.kind === 'linear') {
        const inF = Number(elementParam(e, 'in_features'));
        const outF = Number(elementParam(e, 'out_features'));
        if (Number.isFinite(inF) && Number.isFinite(outF)) {
            const hasBias = elementParam(e, 'bias') !== false;
            return repeat * (inF * outF + (hasBias ? outF : 0));
        }
    }
    else if (e.kind === 'embedding') {
        const numE = Number(elementParam(e, 'num_embeddings'));
        const dim = Number(elementParam(e, 'embedding_dim'));
        if (Number.isFinite(numE) && Number.isFinite(dim))
            return repeat * numE * dim;
    }
    else if (e.kind === 'norm' || e.kind === 'layernorm' || e.kind === 'rmsnorm' || e.kind === 'rms_norm') {
        const ns = elementParam(e, 'normalized_shape');
        const normSize = Array.isArray(ns)
            ? ns.reduce((acc, v) => acc * (Number(v) || 1), 1)
            : Number(ns);
        if (Number.isFinite(normSize) && normSize > 0) {
            const multiplier = (e.kind === 'layernorm' && elementParam(e, 'elementwise_affine') !== false) ? 2 : 1;
            return repeat * normSize * multiplier;
        }
    }
    if (Number.isFinite(e.total_parameters))
        return e.total_parameters;
    return 0;
}
function computeParamCount(modelView) {
    if (Number.isFinite(modelView?.total_parameters))
        return modelView.total_parameters;
    let total = 0;
    for (const e of modelView?.elements || [])
        total += computeElementParamCount(e);
    return total;
}
function formatParamCount(count) {
    if (!Number.isFinite(count) || count <= 0)
        return '0 params';
    if (count >= 1e6)
        return `${(count / 1e6).toFixed(2).replace(/\.?0+$/, '')}M params`;
    if (count >= 1e3)
        return `${(count / 1e3).toFixed(1).replace(/\.0$/, '')}K params`;
    return `${Math.round(count)} params`;
}
// Short tensor shape: 2x4x8 with U+00D7 and no padding. A shape with an
// unknown or empty dimension is not painted at all: no "?", no "None".
function shapeDimsText(value) {
    const shape = Array.isArray(value) ? value : value?.shape;
    if (!Array.isArray(shape) || !shape.length)
        return '';
    const dimensions = shape.map(item => item !== null && typeof item === 'object' ? item.expr : item);
    const texts = dimensions.map(item => (item === null || item === undefined ? '' : String(item).trim()));
    if (texts.some(text => !text || text === '?' || text === 'None' || text === 'null'))
        return '';
    return texts.join('\u00d7');
}
function shapeVariantsText(element) {
    const values = element.shape_variants?.length ? element.shape_variants : [element.output_shape];
    return [...new Set(values.map(shapeDimsText).filter(Boolean))];
}
function button(text, fn, disabled = false) {
    const b = el('button', '', text);
    b.disabled = disabled;
    b.onclick = fn;
    return b;
}
const META_PALETTE_CATEGORIES = [
    { id: 'All', label: 'All' },
    { id: 'I/O', label: 'I/O' },
    { id: 'Layers', label: 'Layers' },
    { id: 'Norms', label: 'Norms' },
    { id: 'Activations', label: 'Activations' },
    { id: 'Ops', label: 'Ops' },
    { id: 'Blocks', label: 'Blocks' },
];
function paletteItemCategory(kind) {
    const family = metaFamily(kind);
    if (family === 'io') return 'I/O';
    if (family === 'norm') return 'Norms';
    if (family === 'activation') return 'Activations';
    if (family === 'operation') return 'Ops';
    if (family === 'composite') return 'Blocks';
    return 'Layers';
}
function isDesktopWorkbench() {
    return window.innerWidth >= 960;
}
let model = null, selected = null, pending = null, owner = null, positions = {}, gesture = null, cameraScale = 1, cameraX = 0, cameraY = 0, panGesture = null, drawerCameraRestore = null, cameraInteraction = 0, drawerGeneration = 0, focusIds = null, libraryTab = 'layers', paletteSearch = '', paletteCategory = 'All', onChange = () => {
}, refreshRoot = () => {
};
const META_TOP_INSET = 60;
function applyCamera() {
    const world = $('meta-world'), work = $('meta-work'), nodes = $('meta-nodes');
    world.style.setProperty('--meta-camera-scale', cameraScale);
    world.style.transformOrigin = 'top left';
    world.style.transform = `translate(${cameraX}px, ${cameraY}px) scale(${cameraScale})`;
    const zoomTier = cameraScale < 0.7 ? 'overview' : cameraScale < 1.25 ? 'normal' : 'detail';
    const tierChanged = work.dataset.zoomTier !== zoomTier;
    work.dataset.zoomTier = zoomTier;
    if (nodes)
        nodes.dataset.zoomTier = zoomTier;
    if (tierChanged && nodes?.children.length)
        reflowMetaLayout();
    $('meta-zoom-level').textContent = Math.round(cameraScale * 100) + '%';
    work.style.overflow = 'hidden';
    requestAnimationFrame(redrawEdges);
}
function clearLayerFocus() {
    focusIds = null;
    for (const card of document.querySelectorAll('.meta-layer.focus-hidden'))
        card.classList.remove('focus-hidden');
    updateFocusControl();
}
function updateFocusControl() {
    const control = document.getElementById('meta-focus-toggle');
    if (!control)
        return;
    control.hidden = !selected && !focusIds;
    control.textContent = focusIds ? 'Show full graph' : 'Focus layer';
    control.title = focusIds
        ? 'Restore the full MetaBlock graph'
        : 'Show only this layer and its directly connected layers';
    control.setAttribute('aria-label', focusIds ? 'Show full graph' : 'Focus selected layer');
    control.setAttribute('aria-pressed', String(!!focusIds));
    control.onclick = focusIds ? fitByUser : focusSelected;
}
function setCameraScale(nextScale) {
    cameraInteraction++;
    const work = $('meta-work');
    const next = Math.max(.03, Math.min(1.5, nextScale));
    const centerX = work.clientWidth / 2, centerY = work.clientHeight / 2;
    const worldX = (centerX - cameraX) / cameraScale;
    const worldY = (centerY - META_TOP_INSET - cameraY) / cameraScale;
    cameraScale = next;
    cameraX = centerX - worldX * next;
    cameraY = centerY - META_TOP_INSET - worldY * next;
    applyCamera();
}
function fitLayers() {
    if (!model) return;
    // Fit is the explicit return from a local layer focus to the full graph.
    clearLayerFocus();
    syncMetaWorldBounds();
    const work = $('meta-work'), world = $('meta-world');
    const width = Number.parseFloat(world.style.width) || 500;
    const height = Number.parseFloat(world.style.height) || 400;
    const horizontalInset = 16;
    const availableWidth = Math.max(1, work.clientWidth - horizontalInset * 2);
    const breadcrumbs = document.getElementById('meta-breadcrumbs');
    const breadcrumbClearance = breadcrumbs && breadcrumbs.childElementCount
        ? Math.max(44, breadcrumbs.offsetHeight + 16)
        : 44;
    const safeTop = META_TOP_INSET + breadcrumbClearance;
    const safeBottom = 60;
    const verticalInset = 16;
    const availableHeight = Math.max(1, work.clientHeight - safeTop - safeBottom - verticalInset * 2);
    const scale = Math.min(1, availableWidth / width, availableHeight / height);
    const renderedWidth = width * scale, renderedHeight = height * scale;
    const x = horizontalInset + (availableWidth - renderedWidth) / 2;
    // The world starts after the work area's 60 px top padding; reserve
    // breadcrumbClearance below that so the top-left io node clears #meta-breadcrumbs.
    const y = breadcrumbClearance + verticalInset + (availableHeight - renderedHeight) / 2;
    cameraScale = scale;
    cameraX = x;
    cameraY = y;
    work.scrollLeft = 0;
    work.scrollTop = 0;
    applyCamera();
    requestAnimationFrame(redrawEdges);
}
function centerLayerInWork(elementId) {
    const card = [...document.querySelectorAll('.meta-layer')]
        .find(item => item.dataset.element === elementId);
    if (!card) return false;
    const work = $('meta-work');
    const x = (Number.parseFloat(card.style.left) || 0) + card.offsetWidth / 2;
    const y = (Number.parseFloat(card.style.top) || 0) + card.offsetHeight / 2;
    cameraX = work.clientWidth / 2 - x * cameraScale;
    cameraY = work.clientHeight / 2 - META_TOP_INSET - y * cameraScale;
    applyCamera();
    return true;
}
function zoomToLayer(elementId, targetScale = 1.4) {
    cameraInteraction++;
    cameraScale = Math.max(0.03, Math.min(1.5, targetScale));
    applyCamera();
    return centerLayerInWork(elementId);
}
function cameraNeedsFit() {
    const work = $('meta-work');
    const safe = work.getBoundingClientRect();
    const top = safe.top + META_TOP_INSET;
    const bottom = safe.bottom - 60;
    return [...document.querySelectorAll('.meta-layer:not(.focus-hidden)')].some(card => {
        const rect = card.getBoundingClientRect();
        return rect.left < safe.left + 8 || rect.right > safe.right - 8
            || rect.top < top || rect.bottom > bottom;
    });
}
let narrowCodeOpen = false;
function syncCodePaneVisibility(rightOpen) {
    const work = $('meta-work');
    const codePane = document.getElementById('meta-code-pane');
    const showCodePane = (isDesktopWorkbench() || narrowCodeOpen) && !rightOpen && !model?.unavailable;
    work.classList.toggle('has-code-pane', showCodePane);
    $('meta-code-toggle').setAttribute('aria-expanded', String(showCodePane));
    if (codePane)
        codePane.classList.toggle('hidden', !showCodePane);
}
function setMetaDrawers({ left, right }, preserveCamera = true) {
    const generation = ++drawerGeneration;
    const work = $('meta-work');
    const hadLeft = work.classList.contains('has-left-drawer');
    const hadRight = work.classList.contains('has-right-drawer');
    const currentName = hadLeft ? 'library' : hadRight ? 'inspector' : null;
    const name = right ? 'inspector' : left ? 'library' : null;
    const centerX = (work.clientWidth / 2 - cameraX) / cameraScale;
    const centerY = (work.clientHeight / 2 - META_TOP_INSET - cameraY) / cameraScale;
    work.classList.toggle('has-left-drawer', left);
    work.classList.toggle('has-right-drawer', right);
    $('meta-left').classList.toggle('hidden', !left);
    $('meta-library').setAttribute('aria-expanded', String(left));
    $('meta-right').classList.toggle('hidden', !right);
    $('meta-inspector').setAttribute('aria-expanded', String(right));
    syncCodePaneVisibility(right);
    requestAnimationFrame(() => {
        if (generation !== drawerGeneration)
            return;
        const reflowed = reflowMetaLayout();
        if (!preserveCamera) {
            fitLayers();
            return;
        }
        if (hadLeft === left && hadRight === right && !reflowed)
            return;
        if (right && !hadRight) {
            if (!currentName && !drawerCameraRestore) {
                drawerCameraRestore = {
                    scale: cameraScale,
                    x: cameraX,
                    y: cameraY,
                    interaction: cameraInteraction,
                };
            }
            if (!centerLayerInWork(selected)) {
                cameraX = work.clientWidth / 2 - centerX * cameraScale;
                cameraY = work.clientHeight / 2 - META_TOP_INSET - centerY * cameraScale;
                applyCamera();
            }
            return;
        }
        if (reflowed) {
            if (name) {
                if (!currentName && !drawerCameraRestore) {
                    drawerCameraRestore = {
                        scale: cameraScale,
                        x: cameraX,
                        y: cameraY,
                        interaction: cameraInteraction,
                    };
                }
                if (!centerLayerInWork(selected)) {
                    cameraX = work.clientWidth / 2 - centerX * cameraScale;
                    cameraY = work.clientHeight / 2 - META_TOP_INSET - centerY * cameraScale;
                    applyCamera();
                }
                return;
            }
            if (drawerCameraRestore) {
                const restore = drawerCameraRestore;
                drawerCameraRestore = null;
                if (restore.interaction === cameraInteraction) {
                    cameraScale = restore.scale;
                    cameraX = restore.x;
                    cameraY = restore.y;
                    applyCamera();
                } else {
                    fitLayers();
                }
                return;
            }
            fitLayers();
            return;
        }
        if (name && cameraNeedsFit()) {
            if (!currentName && !drawerCameraRestore) {
                drawerCameraRestore = {
                    scale: cameraScale,
                    x: cameraX,
                    y: cameraY,
                    interaction: cameraInteraction,
                };
            }
            if (!centerLayerInWork(selected)) {
                cameraX = work.clientWidth / 2 - centerX * cameraScale;
                cameraY = work.clientHeight / 2 - META_TOP_INSET - centerY * cameraScale;
                applyCamera();
            }
            return;
        }
        if (!name && drawerCameraRestore) {
            const restore = drawerCameraRestore;
            drawerCameraRestore = null;
            if (restore.interaction === cameraInteraction) {
                cameraScale = restore.scale;
                cameraX = restore.x;
                cameraY = restore.y;
                applyCamera();
                return;
            }
        }
        cameraX = work.clientWidth / 2 - centerX * cameraScale;
        cameraY = work.clientHeight / 2 - META_TOP_INSET - centerY * cameraScale;
        applyCamera();
    });
}
function showMetaDrawer(name, preserveCamera = true) {
    const work = $('meta-work');
    if (name === 'inspector') {
        setMetaDrawers({
            left: isDesktopWorkbench() ? work.classList.contains('has-left-drawer') : false,
            right: true,
        }, preserveCamera);
        return;
    }
    if (name === 'library') {
        setMetaDrawers({
            left: true,
            right: isDesktopWorkbench() ? work.classList.contains('has-right-drawer') : false,
        }, preserveCamera);
        return;
    }
    setMetaDrawers({ left: false, right: false }, preserveCamera);
}
function focusSelected() {
    if (!selected || !model)
        return;
    // Focus is a canvas-reading mode. Close floating side panels first so the
    // neighborhood gets the full work area instead of competing with the
    // Inspector or Layer library for width.
    showMetaDrawer(null);
    requestAnimationFrame(applySelectedLayerFocus);
}
function applySelectedLayerFocus() {
    if (!selected || !model)
        return;
    const work = $('meta-work');
    // Browser focus or scrolling a layer into view can scroll the work area.
    // Camera coordinates assume its origin is unscrolled.
    work.scrollLeft = 0;
    work.scrollTop = 0;
    const cards = new Map([...document.querySelectorAll('.meta-layer')].map(card => [card.dataset.element, card]));
    const nextFocusIds = new Set([selected]);
    for (const edge of model.edges || []) {
        if (edge.source.element_id === selected) nextFocusIds.add(edge.target.element_id);
        if (edge.target.element_id === selected) nextFocusIds.add(edge.source.element_id);
    }
    // Focus is a true local view: hide unrelated cards and their wires instead
    // of leaving partially clipped cards beneath the inspector or bottom dock.
    // Fit layers restores the complete scope.
    focusIds = nextFocusIds;
    for (const [id, card] of cards) {
        card.classList.toggle('focus-hidden', !nextFocusIds.has(id));
    }
    updateFocusControl();
    const focusCards = [...focusIds].map(id => cards.get(id)).filter(Boolean);
    if (!focusCards.length)
        return;
    cameraInteraction++;
    const bounds = focusCards.reduce((result, card) => {
        const x = Number.parseFloat(card.style.left) || 0, y = Number.parseFloat(card.style.top) || 0;
        return {
            left: Math.min(result.left, x), top: Math.min(result.top, y),
            right: Math.max(result.right, x + card.offsetWidth),
            bottom: Math.max(result.bottom, y + card.offsetHeight),
        };
    }, { left: Infinity, top: Infinity, right: -Infinity, bottom: -Infinity });
    const availableWidth = Math.max(1, work.clientWidth - 64);
    const availableHeight = Math.max(1, work.clientHeight - META_TOP_INSET - 60 - 64);
    cameraScale = Math.min(1, availableWidth / (bounds.right - bounds.left), availableHeight / (bounds.bottom - bounds.top));
    const centerX = (bounds.left + bounds.right) / 2, centerY = (bounds.top + bounds.bottom) / 2;
    cameraX = work.clientWidth / 2 - centerX * cameraScale;
    cameraY = work.clientHeight / 2 - META_TOP_INSET - centerY * cameraScale;
    applyCamera();
    // Zoom tiers can change card heights (for example by revealing shapes).
    // Recenter using the dimensions actually rendered at the new zoom.
    const renderedBounds = focusCards.reduce((result, card) => {
        const x = Number.parseFloat(card.style.left) || 0, y = Number.parseFloat(card.style.top) || 0;
        return {left: Math.min(result.left, x), top: Math.min(result.top, y),
            right: Math.max(result.right, x + card.offsetWidth),
            bottom: Math.max(result.bottom, y + card.offsetHeight)};
    }, {left: Infinity, top: Infinity, right: -Infinity, bottom: -Infinity});
    cameraX = work.clientWidth / 2 - (renderedBounds.left + renderedBounds.right) / 2 * cameraScale;
    cameraY = work.clientHeight / 2 - META_TOP_INSET - (renderedBounds.top + renderedBounds.bottom) / 2 * cameraScale;
    applyCamera();
    redrawEdges();
}
function toggleMetaDrawer(name, id) {
    const opening = $(id).classList.contains('hidden');
    const work = $('meta-work');
    if (name === 'library') {
        setMetaDrawers({
            left: opening,
            right: isDesktopWorkbench() ? work.classList.contains('has-right-drawer') : false,
        });
        return;
    }
    if (name === 'inspector') {
        setMetaDrawers({
            left: isDesktopWorkbench() ? work.classList.contains('has-left-drawer') : false,
            right: opening,
        });
        return;
    }
    showMetaDrawer(opening ? name : null);
}
function fitByUser() {
    cameraInteraction++;
    drawerCameraRestore = null;
    fitLayers();
}
let viewRequestGeneration = 0, viewTargetId = null;
// Serialize reads and mutations for each model, while allowing unrelated models
// to open independently. A failed operation must not block subsequent actions.
const modelQueues = new Map(), modelRevisions = new Map();
function enqueueModel(id, operation) {
    const previous = modelQueues.get(id) || Promise.resolve();
    const current = previous.catch(() => {}).then(operation);
    modelQueues.set(id, current);
    current.finally(() => {
        if (modelQueues.get(id) === current) modelQueues.delete(id);
    }).catch(() => {});
    return current;
}
function rememberRevision(id, view) {
    modelRevisions.set(id, view.revision);
    return view;
}
// Expansion is keyed by occurrence path, never by definition or element ID alone.
let expansionGeneration = 0, expanded = new Set(), projections = new Map(), childSelection = null;
function resetExpansions() {
    expansionGeneration++;
    expanded = new Set(); projections = new Map(); childSelection = null;
}
function invalidateProjections() {
    expansionGeneration++;
    projections = new Map(); childSelection = null;
}
const occurrenceKey = path => JSON.stringify(path);
function toggleExpansion(path) {
    const key = occurrenceKey(path);
    if (expanded.has(key)) {
        expanded.delete(key);
        if (childSelection) {
            const selectedPath = JSON.parse(childSelection.path);
            if (path.every((part, index) => selectedPath[index] === part)) childSelection = null;
        }
        if (projections.get(key)?.error) projections.delete(key);
    } else expanded.add(key);
    render();
}
function loadProjection(path, groupId) {
    const key = occurrenceKey(path);
    if (projections.has(key)) return;
    const generation = expansionGeneration, id = model.id, revision = model.revision;
    projections.set(key, { loading: true });
    request('meta/view', { id, scope: 'group:' + groupId }).then(view => {
        if (generation !== expansionGeneration || model?.id !== id || model?.revision !== revision) return;
        projections.set(key, view.revision === revision ? { view } : { error: 'Model changed. Reopen this group to refresh.' });
        if (expanded.has(key)) render();
    }).catch(error => {
        if (generation !== expansionGeneration || model?.id !== id || model?.revision !== revision) return;
        projections.set(key, { error: error.message });
        if (expanded.has(key)) render();
    });
}
function expansionButton(path, name) {
    const key = occurrenceKey(path), isOpen = expanded.has(key);
    const control = el('button', 'meta-expand-group', isOpen ? '−' : '+');
    control.type = 'button';
    control.setAttribute('aria-expanded', String(isOpen));
    control.setAttribute('aria-label', `${isOpen ? 'Collapse' : 'Expand'} ${name}`);
    control.onpointerdown = event => event.stopPropagation();
    control.onclick = event => { event.stopPropagation(); toggleExpansion(path); };
    return control;
}
function renderExpansion(path, groupId, ancestors) {
    const key = occurrenceKey(path);
    if (!expanded.has(key)) return null;
    const frame = el('section', 'meta-expanded-group');
    frame.dataset.instancePath = key;
    frame.setAttribute('aria-label', 'Expanded group');
    if (ancestors.includes(groupId)) {
        frame.append(el('p', 'meta-expanded-message', 'Recursive group — open its scope to inspect.'));
        return frame;
    }
    loadProjection(path, groupId);
    const entry = projections.get(key);
    if (!entry.view) {
        frame.append(el('p', 'meta-expanded-message', entry.error || 'Loading group…'));
        return frame;
    }
    const view = entry.view, graph = el('div', 'meta-expanded-graph');
    const svg = document.createElementNS('http://www.w3.org/2000/svg', 'svg');
    svg.classList.add('meta-expanded-edges');
    svg.setAttribute('aria-hidden', 'true');
    graph.append(svg);
    for (const element of view.elements || []) {
        const childPath = [...path, element.id];
        const node = el('div', 'meta-child-node');
        node.dataset.element = element.id;
        node.dataset.instancePath = occurrenceKey(childPath);
        const body = el('div', 'meta-child-body');
        const select = el('button', 'meta-child-select');
        select.type = 'button';
        select.setAttribute('aria-label', `Select ${element.name}`);
        select.append(byhandNode(element, metaNodeType(element), element.name, layerDimsSummary(element)));
        select.onclick = event => {
            event.stopPropagation(); selected = null;
            childSelection = { path: occurrenceKey(childPath), element, scope: view.scope };
            document.querySelectorAll('.meta-child-select.active').forEach(item => item.classList.remove('active'));
            document.querySelectorAll('#meta-nodes > .meta-layer.active').forEach(item => item.classList.remove('active'));
            select.classList.add('active'); updateFocusControl();
            renderInspector($('meta-right')); highlightCodeForElement(element.id, element);
        };
        if (childSelection?.path === occurrenceKey(childPath)) select.classList.add('active');
        body.append(select);
        if (element.group_id) body.append(expansionButton(childPath, element.name));
        node.append(body);
        if (element.group_id) {
            const nested = renderExpansion(childPath, element.group_id, [...ancestors, groupId]);
            if (nested) node.append(nested);
        }
        graph.append(node);
    }
    graph._projection = view;
    frame.append(graph);
    return frame;
}
function layoutExpandedGraphs() {
    // Lay out deepest frames first so their measured size is included in the parent.
    const graphs = [...document.querySelectorAll('.meta-expanded-graph')].reverse();
    for (const graph of graphs) {
        const nodes = [...graph.querySelectorAll(':scope > .meta-child-node')];
        const sizes = Object.fromEntries(nodes.map(node => [node.dataset.element, { width: node.offsetWidth, height: node.offsetHeight }]));
        const layout = assignByhandVerticalPositions({ ...graph._projection, layout: {} }, sizes);
        let width = 220, height = 60;
        for (const node of nodes) {
            const pos = layout.positions[node.dataset.element];
            node.style.left = pos.x + 'px'; node.style.top = pos.y + 'px';
            width = Math.max(width, pos.x + node.offsetWidth + 24);
            height = Math.max(height, pos.y + node.offsetHeight + 24);
        }
        graph.style.width = (width + 160) + 'px'; graph.style.height = height + 'px';
    }
}
function drawExpandedEdges() {
    for (const graph of document.querySelectorAll('.meta-expanded-graph')) {
        const svg = graph.querySelector(':scope > svg'), rect = graph.getBoundingClientRect();
        svg.replaceChildren();
        const nodes = [...graph.querySelectorAll(':scope > .meta-child-node')];
        const boxes = nodes.map(node => {
            const r = node.getBoundingClientRect();
            return { id: node.dataset.element, left: (r.left - rect.left) / cameraScale,
                right: (r.right - rect.left) / cameraScale, top: (r.top - rect.top) / cameraScale,
                bottom: (r.bottom - rect.top) / cameraScale };
        });
        let lane = 0;
        for (const edge of graph._projection.edges || []) {
            const source = nodes.find(node => node.dataset.element === edge.source.element_id)?.querySelector(':scope > .meta-child-body');
            const target = nodes.find(node => node.dataset.element === edge.target.element_id)?.querySelector(':scope > .meta-child-body');
            if (!source || !target) continue;
            const a = source.closest('.meta-child-node').getBoundingClientRect(), b = target.getBoundingClientRect();
            const ax = (a.left + a.width / 2 - rect.left) / cameraScale, ay = (a.bottom - rect.top) / cameraScale;
            const bx = (b.left + b.width / 2 - rect.left) / cameraScale, by = (b.top - rect.top) / cameraScale;
            const obstacles = boxes.filter(box => box.id !== edge.source.element_id && box.id !== edge.target.element_id);
            const routed = routeByhandVerticalEdge(ax, ay, bx, by, 'top', obstacles, by < ay, lane++);
            const wire = document.createElementNS(svg.namespaceURI, 'path');
            wire.setAttribute('d', buildRoundedOrthogonalPath(routed.points, 8));
            wire.setAttribute('class', 'meta-child-wire');
            wire.dataset.edgeId = edge.id;
            svg.append(wire);
        }
    }
}
function focusConnectionShortcut() {
    const shortcut = $('meta-skip-connections');
    if (!shortcut.hidden)
        shortcut.focus({ preventScroll: true });
}
export async function openMeta(id, instance, notify, refresh) {
    viewTargetId = id;
    const generation = ++viewRequestGeneration;
    const nextModel = await enqueueModel(id, async () => rememberRevision(id, await request('meta/view', { id })));
    if (generation !== viewRequestGeneration) return;
    resetExpansions();
    owner = instance;
    onChange = notify;
    refreshRoot = refresh;
    selected = null;
    narrowCodeOpen = false;
    pending = null;
    focusIds = null;
    paletteSearch = '';
    paletteCategory = 'All';
    updateFocusControl();
    model = nextModel;
    $('meta-inspect-live').classList.toggle('hidden', !owner || !!model.unavailable);
    $('meta-inspect-live').hidden = !owner || !!model.unavailable;
    cameraScale = 1;
    cameraX = 0;
    cameraY = 0;
    drawerCameraRestore = null;
    cameraInteraction = 0;
    drawerGeneration = 0;
    panGesture = null;
    $('meta-dialog').showModal();
    hideEdgeTooltip();
    setMetaDrawers({
        left: !!model.unavailable,
        right: false,
    }, false);
    render(true);
    focusConnectionShortcut();
}
async function edit(op, data = {}) {
    const generation = viewRequestGeneration;
    const id = model.id, scope = model.scope;
    const refreshEditedRoot = refreshRoot;
    try {
        const nextModel = await enqueueModel(id, async () => {
            const edited = rememberRevision(id,
                await request('meta/edit/' + op, { id, scope, revision: modelRevisions.get(id), ...data }));
            // An action can be made in the still-visible old scope while a
            // navigation is queued. Keep that action and refresh the new scope.
            if (generation === viewRequestGeneration && viewTargetId === id && model?.id === id && model.scope !== scope)
                return rememberRevision(id, await request('meta/view', { id, scope: model.scope }));
            return edited;
        });
        if (op === 'materialize')
            await refreshEditedRoot();
        if (generation !== viewRequestGeneration || viewTargetId !== id || model?.id !== id) return;
        model = nextModel;
        invalidateProjections();
        if (generation === viewRequestGeneration) render();
    }
    catch (e) {
        if (generation !== viewRequestGeneration || viewTargetId !== id || model?.id !== id) return;
        $('meta-error').textContent = e.message;
        onChange(e.message, true);
    }
}
function intent(type, args = {}) {
    return edit('apply', { intent: { type, scope: model.scope, ...args } });
}
async function openScope(scope) {
    const id = model.id;
    viewTargetId = id;
    const generation = ++viewRequestGeneration;
    try {
        const nextModel = await enqueueModel(id, async () => rememberRevision(id,
            await request('meta/view', { id, scope })));
        if (generation !== viewRequestGeneration) return;
        resetExpansions();
        model = nextModel;
        selected = null;
        pending = null;
        focusIds = null;
        updateFocusControl();
        render(true);
        focusConnectionShortcut();
    }
    catch (e) {
        if (generation === viewRequestGeneration) onChange(e.message, true);
    }
}
function field(value, handler, kind = 'text', disabled = false) {
    const i = el('input');
    i.type = kind;
    i.value = kind === 'checkbox' ? '' : typeof value === 'string' ? value : JSON.stringify(value);
    if (kind === 'checkbox')
        i.checked = !!value;
    i.disabled = disabled;
    i.onchange = () => {
        try {
            handler(kind === 'checkbox' ? i.checked : kind === 'number' ? Number(i.value) : JSON.parse(i.value));
        }
        catch (e) {
            onChange('Invalid JSON parameter', true);
        }
    };
    return i;
}
function parameter(parent, label, value, handler, disabled = false, plainText = false) {
    const l = el('label', 'meta-small', label);
    const type = typeof value === 'boolean' ? 'checkbox' : typeof value === 'number' ? 'number' : 'text';
    const input = field(value, handler, type, disabled);
    if (type === 'text') {
        if (plainText) {
            input.value = value ?? '';
            input.onchange = () => handler(input.value);
        }
        else {
            input.value = JSON.stringify(value);
        }
    }
    l.append(input);
    parent.append(l);
}
function showCodeDocument(title, content, filename) {
    $('meta-code-title').textContent = title;
    $('meta-code').textContent = content;
    $('meta-code-download').dataset.filename = filename;
    $('meta-code-status').textContent = `${content.split('\n').length} lines`;
    $('meta-code-dialog').showModal();
}
let lastLayoutMeta = null;
function measureCardSizes() {
    const nodes = $('meta-nodes');
    const sizes = {};
    if (!nodes)
        return sizes;
    for (const card of nodes.children) {
        if (card.dataset.element && card.offsetWidth > 0 && card.offsetHeight > 0)
            sizes[card.dataset.element] = { width: card.offsetWidth, height: card.offsetHeight };
    }
    return sizes;
}
function depthPositions(sizes = measureCardSizes()) {
    const key = model.id + ':' + model.scope;
    const result = assignByhandVerticalPositions(model, sizes, model.layout || {});
    lastLayoutMeta = result;
    const work = $('meta-work');
    if (work)
        work.dataset.vertical = result.verticalFlow ? 'true' : 'false';
    positions[key] = result.positions;
    return positions[key];
}
function syncMetaWorldBounds() {
    const world = $('meta-world'), nodes = $('meta-nodes');
    if (!world || !nodes)
        return false;
    let maxX = 500, maxY = 400;
    for (const card of nodes.children) {
        const x = Number.parseFloat(card.style.left) || 0;
        const y = Number.parseFloat(card.style.top) || 0;
        maxX = Math.max(maxX, x + card.offsetWidth);
        maxY = Math.max(maxY, y + card.offsetHeight);
    }
    const width = maxX + 'px', height = maxY + 'px';
    const changed = world.style.width !== width || world.style.height !== height;
    world.style.width = width;
    world.style.height = height;
    $('meta-edges').setAttribute('width', maxX);
    $('meta-edges').setAttribute('height', maxY);
    return changed;
}
function reflowMetaLayout() {
    if (!model)
        return false;
    const pos = depthPositions(), nodes = $('meta-nodes');
    let changed = false;
    for (const card of nodes.children) {
        const next = pos[card.dataset.element];
        if (!next)
            continue;
        const left = next.x + 'px', top = next.y + 'px';
        changed ||= card.style.left !== left || card.style.top !== top;
        card.style.left = left;
        card.style.top = top;
    }
    changed = syncMetaWorldBounds() || changed;
    if (changed)
        requestAnimationFrame(redrawEdges);
    return changed;
}
function portId(e, k, p) {
    return `meta-${e}-${k}-${p}`;
}
function portName(port, direction) {
    const label = el('span', 'port-name', port.name);
    label.title = port.name;
    label.setAttribute('aria-label', `${direction} ${port.name}`);
    return label;
}
function portHandle(e, kind, port) {
    const handle = el('button', 'handle meta-port ' + kind + (pending?.id === e.id && pending?.port === port.name ? ' pending' : ''));
    handle.id = portId(e.id, kind, port.name);
    handle.title = `${kind} ${port.name}`;
    handle.setAttribute('aria-label', handle.title);
    if (kind === 'in' && (model.edges || []).some(edge => edge.target.element_id === e.id && edge.target.port === port.name))
        handle.classList.add('bound');
    handle.onclick = event => {
        event.stopPropagation();
        if (kind === 'out') {
            pending = { id: e.id, port: port.name };
            render();
        }
        else if (pending) {
            const source = pending;
            pending = null;
            intent('connect', { source: { element_id: source.id, port: source.port }, target: { element_id: e.id, port: port.name } });
        }
        else
            onChange('Select an output first');
    };
    return handle;
}
function hideEdgeTooltip(edgeId = null) {
    const tooltip = $('meta-edge-tooltip');
    if (!tooltip || (edgeId && tooltip.dataset.edgeId !== edgeId))
        return;
    tooltip.hidden = true;
    tooltip.setAttribute('aria-hidden', 'true');
    delete tooltip.dataset.edgeId;
    $('meta-edges')?.classList.remove('has-hovered-edge');
}
function showEdgeTooltip(event, edgeId, description, avoidCards = false) {
    const tooltip = $('meta-edge-tooltip');
    if (!tooltip)
        return;
    tooltip.textContent = description;
    tooltip.dataset.edgeId = edgeId;
    tooltip.hidden = false;
    tooltip.setAttribute('aria-hidden', 'false');
    $('meta-edges')?.classList.add('has-hovered-edge');
    const rect = tooltip.getBoundingClientRect();
    const gap = 12, margin = 8;
    let left = Math.min(event.clientX + gap, window.innerWidth - rect.width - margin);
    let top = Math.min(event.clientY + gap, window.innerHeight - rect.height - margin);
    left = Math.max(margin, left);
    top = Math.max(margin, top);
    if (avoidCards) {
        const work = $('meta-work').getBoundingClientRect();
        const safe = {
            left: Math.max(margin, work.left + margin),
            right: Math.min(window.innerWidth - margin, work.right - margin),
            top: Math.max(margin, work.top + 64),
            bottom: Math.min(window.innerHeight - margin, work.bottom - 64),
        };
        const clamp = (x, y) => ({
            left: Math.max(safe.left, Math.min(x, safe.right - rect.width)),
            top: Math.max(safe.top, Math.min(y, safe.bottom - rect.height)),
        });
        const candidates = [
            clamp(event.clientX + gap, event.clientY + gap),
            clamp(event.clientX - rect.width - gap, event.clientY + gap),
            clamp(event.clientX + gap, event.clientY - rect.height - gap),
            clamp(event.clientX - rect.width - gap, event.clientY - rect.height - gap),
            clamp(safe.left, safe.top),
            clamp(safe.right - rect.width, safe.top),
            clamp(safe.left, safe.bottom - rect.height),
            clamp(safe.right - rect.width, safe.bottom - rect.height),
            clamp((safe.left + safe.right - rect.width) / 2, safe.top),
        ];
        const occupied = [...document.querySelectorAll('.meta-layer:not(.focus-hidden), .meta-dialog .meta-pill, .meta-left:not(.hidden), .meta-right:not(.hidden)')]
            .filter(element => !element.hidden)
            .map(element => element.getBoundingClientRect());
        const free = candidates.find(point => occupied.every(box =>
            point.left + rect.width <= box.left || point.left >= box.right
            || point.top + rect.height <= box.top || point.top >= box.bottom));
        if (free) ({left, top} = free);
    }
    tooltip.style.left = `${left}px`;
    tooltip.style.top = `${top}px`;
}
function showEdgeTooltipForTarget(target, edgeId, description) {
    const length = target.getTotalLength();
    const matrix = target.getScreenCTM();
    if (!matrix || !Number.isFinite(length))
        return;
    const midpoint = target.getPointAtLength(length / 2);
    const point = new DOMPoint(midpoint.x, midpoint.y).matrixTransform(matrix);
    showEdgeTooltip({clientX: point.x, clientY: point.y}, edgeId, description, true);
}
function buildRoundedOrthogonalPath(points, radius = 8) {
    if (!points.length)
        return '';
    if (points.length <= 2)
        return `M ${points[0][0]} ${points[0][1]} L ${points[points.length - 1][0]} ${points[points.length - 1][1]}`;
    const parts = [`M ${points[0][0]} ${points[0][1]}`];
    for (let i = 1; i < points.length - 1; i++) {
        const [px, py] = points[i - 1], [cx, cy] = points[i], [nx, ny] = points[i + 1];
        const dx1 = cx - px, dy1 = cy - py, dx2 = nx - cx, dy2 = ny - cy;
        const len1 = Math.hypot(dx1, dy1), len2 = Math.hypot(dx2, dy2);
        const r = Math.min(radius, len1 / 2, len2 / 2);
        if (r < 0.5 || !len1 || !len2) {
            parts.push(`L ${cx} ${cy}`);
            continue;
        }
        const sx = cx - (dx1 / len1) * r, sy = cy - (dy1 / len1) * r;
        const ex = cx + (dx2 / len2) * r, ey = cy + (dy2 / len2) * r;
        parts.push(`L ${sx} ${sy} Q ${cx} ${cy} ${ex} ${ey}`);
    }
    const [lx, ly] = points[points.length - 1];
    parts.push(`L ${lx} ${ly}`);
    return parts.join(' ');
}
function buildArrowhead(points, size) {
    if (points.length < 2)
        return '';
    const [px, py] = points[points.length - 2], [bx, by] = points[points.length - 1];
    const len = Math.hypot(bx - px, by - py) || 1;
    const ux = (bx - px) / len, uy = (by - py) / len;
    const x1 = bx - ux * size - uy * size * 0.65, y1 = by - uy * size + ux * size * 0.65;
    const x2 = bx - ux * size + uy * size * 0.65, y2 = by - uy * size - ux * size * 0.65;
    return `M ${x1} ${y1} L ${bx} ${by} L ${x2} ${y2}`;
}
function pathClearOfBoxes(points, boxes, pad = 6) {
    for (let i = 0; i < points.length - 1; i++) {
        const [x1, y1] = points[i], [x2, y2] = points[i + 1];
        const minX = Math.min(x1, x2) - pad, maxX = Math.max(x1, x2) + pad;
        const minY = Math.min(y1, y2) - pad, maxY = Math.max(y1, y2) + pad;
        for (const box of boxes) {
            if (maxX > box.left && minX < box.right && maxY > box.top && minY < box.bottom)
                return false;
        }
    }
    return true;
}
function routeByhandVerticalEdge(ax, ay, bx, by, targetSide, obstacles, isSkip, skipIndex) {
    const pad = 6;
    const spanTop = Math.min(ay, by) - 16, spanBottom = Math.max(ay, by) + 16;
    const spanBoxes = obstacles.filter(box => box.bottom >= spanTop && box.top <= spanBottom);
    const maxRight = Math.max(ax, bx, ...spanBoxes.map(box => box.right));
    const bypassX = maxRight + 22 + skipIndex * 16;
    if (!isSkip && by >= ay - 2) {
        let candidate = null;
        if (targetSide === 'left') {
            candidate = ax <= bx - 4
                ? [[ax, ay], [ax, by], [bx, by]]
                : [[ax, ay], [ax, ay + 12], [bx - 16, ay + 12], [bx - 16, by], [bx, by]];
        }
        else if (targetSide === 'right') {
            candidate = ax >= bx + 4
                ? [[ax, ay], [ax, by], [bx, by]]
                : [[ax, ay], [ax, ay + 12], [bx + 16, ay + 12], [bx + 16, by], [bx, by]];
        }
        else if (Math.abs(bx - ax) < 1.5) {
            candidate = [[ax, ay], [bx, by]];
        }
        else {
            const midY = (ay + by) / 2;
            candidate = [[ax, ay], [ax, midY], [bx, midY], [bx, by]];
        }
        if (pathClearOfBoxes(candidate, obstacles, pad))
            return { points: candidate, bypassed: false };
    }
    const y1 = ay + 12;
    if (targetSide === 'right')
        return { points: [[ax, ay], [ax, y1], [bypassX, y1], [bypassX, by], [bx, by]], bypassed: true };
    if (targetSide === 'left') {
        const y2 = by - 14;
        return { points: [[ax, ay], [ax, y1], [bypassX, y1], [bypassX, y2], [bx - 16, y2], [bx - 16, by], [bx, by]], bypassed: true };
    }
    const y2 = by - 12;
    return { points: [[ax, ay], [ax, y1], [bypassX, y1], [bypassX, y2], [bx, y2], [bx, by]], bypassed: true };
}
function redrawEdges() {
    const svg = $('meta-edges'), world = $('meta-world');
    if (!svg || !model)
        return;
    hideEdgeTooltip();
    svg.replaceChildren();
    const wr = world.getBoundingClientRect();
    const cards = [...document.querySelectorAll('.meta-layer:not(.focus-hidden)')].map(card => {
        const rect = card.getBoundingClientRect();
        return {
            id: card.dataset.element,
            left: (rect.left - wr.left) / cameraScale,
            right: (rect.right - wr.left) / cameraScale,
            top: (rect.top - wr.top) / cameraScale,
            bottom: (rect.bottom - wr.top) / cameraScale,
        };
    });
    const verticalFlow = !!lastLayoutMeta?.verticalFlow;
    const depths = lastLayoutMeta?.depths || {};
    const shapeLabels = [];
    const junctionDrawn = new Set();
    const usedLanes = [];
    const usedPaths = [];
    let skipLaneIndex = 0;
    const residualEdges = document.createElementNS(svg.namespaceURI, 'g');
    const mainEdges = document.createElementNS(svg.namespaceURI, 'g');
    for (const e of model.edges || []) {
        if (focusIds && (!focusIds.has(e.source.element_id) || !focusIds.has(e.target.element_id)))
            continue;
        const a = $(portId(e.source.element_id, 'out', e.source.port)), b = $(portId(e.target.element_id, 'in', e.target.port));
        if (!a || !b)
            continue;
        const ar = a.getBoundingClientRect(), br = b.getBoundingClientRect();
        const ax = (ar.x + ar.width / 2 - wr.x) / cameraScale, ay = (ar.y + ar.height / 2 - wr.y) / cameraScale;
        const bx = (br.x + br.width / 2 - wr.x) / cameraScale, by = (br.y + br.height / 2 - wr.y) / cameraScale;
        const obstacles = cards.filter(card => card.id !== e.source.element_id && card.id !== e.target.element_id);
        let d, arrow, residual;
        if (verticalFlow) {
            const depthDiff = (depths[e.target.element_id] ?? 0) - (depths[e.source.element_id] ?? 0);
            const isSkip = depthDiff > 1 || by < ay - 2;
            const inputWrap = b.closest('.port.input');
            const targetSide = inputWrap ? (inputWrap.classList.contains('incoming-right') ? 'right' : 'left') : 'top';
            const routed = routeByhandVerticalEdge(ax, ay, bx, by, targetSide, obstacles, isSkip, skipLaneIndex);
            if (routed.bypassed)
                skipLaneIndex++;
            d = buildRoundedOrthogonalPath(routed.points, 8);
            arrow = buildArrowhead(routed.points, 4.5 / cameraScale);
            residual = isSkip || routed.bypassed;
        }
        else {
            const route = routeWireAroundBoxes(ax, ay, bx, by, obstacles, 5.5 / cameraScale, usedLanes, usedPaths);
            d = route.curve;
            arrow = route.arrow;
            if (route.lane)
                usedLanes.push(route.lane);
            if (route.points)
                usedPaths.push(route.points);
            const distance = Math.hypot(bx - ax, by - ay);
            residual = distance > 420 || (route.points?.length > 5);
        }
        const relatedToSelection = selected === e.source.element_id || selected === e.target.element_id;
        const focusTone = selected ? (relatedToSelection ? ' related' : ' unrelated') : '';
        const fanOut = (model.edges || []).filter(edge =>
            edge.source.element_id === e.source.element_id && edge.source.port === e.source.port).length > 1;
        const quiet = residual || fanOut;
        const tone = residual ? 'residual' : fanOut ? 'fanout' : '';
        const edgeLayer = quiet ? residualEdges : mainEdges;
        const edgeDescription = `${e.source.element_id}.${e.source.port} → ${e.target.element_id}.${e.target.port}`;
        const halo = edgePath(edgeLayer, d, 'edge-halo' + (tone ? ` ${tone}` : '') + focusTone);
        halo.style.strokeWidth = `${(relatedToSelection ? 5 : 4) / cameraScale}px`;
        const wire = edgePath(edgeLayer, d, 'meta-wire' + (tone ? ` ${tone}` : '') + focusTone);
        wire.dataset.edgeId = e.id;
        wire.dataset.source = `${e.source.element_id}.${e.source.port}`;
        wire.dataset.target = `${e.target.element_id}.${e.target.port}`;
        wire.setAttribute('aria-label', edgeDescription);
        wire.style.strokeWidth = `${(relatedToSelection ? 1.8 : quiet ? 1.2 : 1.4) / cameraScale}px`;
        const head = edgePath(edgeLayer, arrow, 'meta-arrow' + (tone ? ` ${tone}` : '') + focusTone);
        head.style.strokeWidth = `${(relatedToSelection ? 1.8 : 1.4) / cameraScale}px`;
        if (fanOut) {
            const sourceKey = `${e.source.element_id}.${e.source.port}`;
            if (!junctionDrawn.has(sourceKey)) {
                junctionDrawn.add(sourceKey);
                const dot = document.createElementNS(svg.namespaceURI, 'circle');
                dot.setAttribute('class', 'meta-junction-dot');
                dot.setAttribute('cx', String(ax));
                dot.setAttribute('cy', String(ay + 10));
                dot.setAttribute('r', String(3 / Math.max(0.75, cameraScale)));
                mainEdges.append(dot);
            }
        }
        const edgeShape = shapeDimsText(e.shape);
        if (edgeShape)
            shapeLabels.push({ wire, text: edgeShape, edgeId: e.id });
        for (const hit of [false, true]) {
            const p = document.createElementNS('http://www.w3.org/2000/svg', 'path');
            p.setAttribute('d', d);
            p.dataset.edgeId = e.id;
            p.dataset.source = wire.dataset.source;
            p.dataset.target = wire.dataset.target;
            if (hit) {
                p.classList.add('edge-hit');
                p.setAttribute('role', 'button');
                p.setAttribute('tabindex', '0');
                p.setAttribute('aria-label', edgeDescription);
                p.setAttribute('aria-description', 'Press Enter or Space to disconnect.');
                p.setAttribute('aria-describedby', 'meta-edge-tooltip');
                const title = document.createElementNS(svg.namespaceURI, 'title');
                title.textContent = edgeDescription;
                p.append(title);
                const reveal = event => {
                    halo.classList.add('hovered');
                    wire.classList.add('hovered');
                    head.classList.add('hovered');
                    mainEdges.querySelector(`.meta-shape-label[data-edge-id="${CSS.escape(e.id)}"]`)?.classList.add('hovered');
                    if (Number.isFinite(event?.clientX) && Number.isFinite(event?.clientY))
                        showEdgeTooltip(event, e.id, edgeDescription);
                    else
                        showEdgeTooltipForTarget(p, e.id, edgeDescription);
                };
                const conceal = () => {
                    if (p.matches(':hover, :focus'))
                        return;
                    halo.classList.remove('hovered');
                    wire.classList.remove('hovered');
                    head.classList.remove('hovered');
                    mainEdges.querySelector(`.meta-shape-label[data-edge-id="${CSS.escape(e.id)}"]`)?.classList.remove('hovered');
                    hideEdgeTooltip(e.id);
                };
                p.onpointerenter = reveal;
                p.onpointermove = event => {
                    if ($('meta-edge-tooltip')?.dataset.edgeId === e.id)
                        showEdgeTooltip(event, e.id, edgeDescription);
                };
                p.onpointerleave = conceal;
                p.onfocus = () => reveal(null);
                p.onblur = conceal;
                p.onclick = async () => {
                    if (await ask({ title: 'Disconnect this edge?', confirmLabel: 'Disconnect', danger: true }))
                        intent('disconnect', { edge_id: e.id });
                };
                p.onkeydown = async event => {
                    if (event.key !== 'Enter' && event.key !== ' ')
                        return;
                    event.preventDefault();
                    if (!event.repeat && await ask({ title: 'Disconnect this edge?', confirmLabel: 'Disconnect', danger: true }))
                        intent('disconnect', { edge_id: e.id });
                };
            }
            edgeLayer.append(p);
        }
    }
    // Keep the forward path visually continuous above long skip/residual routes.
    drawExpandedEdges();
    svg.append(residualEdges, mainEdges);
    drawEdgeShapes(mainEdges, shapeLabels, cards);
}
function drawEdgeShapes(svg, labels, obstacles) {
    // Measuring text needs a rendered dialog: a closed MetaBlock has no layout.
    if (!$('meta-dialog')?.open)
        return;
    const fontSize = 10 / cameraScale, haloWidth = 2.6 / cameraScale;
    const sample = 8 / cameraScale, lift = 13 / cameraScale;
    const taken = [];
    for (const { wire, text, edgeId } of labels) {
        const length = wire.getTotalLength();
        if (!Number.isFinite(length) || length <= 0)
            continue;
        const label = document.createElementNS('http://www.w3.org/2000/svg', 'text');
        label.setAttribute('class', 'meta-edge-shape meta-shape-label');
        label.dataset.edgeId = edgeId;
        label.style.fontSize = `${fontSize}px`;
        label.style.strokeWidth = `${haloWidth}px`;
        label.textContent = text;
        svg.append(label);
        // The label sits beside the wire, never on it, and only where it lies
        // on free canvas: a shape written across a card (or across the shape of
        // another wire) would soil the figure, and each card already repeats
        // its own shape under its name.
        const box = label.getBBox();
        const width = box.width, height = box.height;
        const free = (x, y) => {
            const rect = {left: x - width / 2, right: x + width / 2,
                top: y - height / 2, bottom: y + height / 2};
            const clear = other => rect.left >= other.right || rect.right <= other.left
                || rect.top >= other.bottom || rect.bottom <= other.top;
            return obstacles.every(clear) && taken.every(clear);
        };
        let placement = null;
        for (const ratio of [0.5, 0.36, 0.64, 0.24, 0.76]) {
            const at = length * ratio;
            const point = wire.getPointAtLength(at);
            const before = wire.getPointAtLength(Math.max(0, at - sample));
            const after = wire.getPointAtLength(Math.min(length, at + sample));
            let nx = -(after.y - before.y), ny = after.x - before.x;
            const norm = Math.hypot(nx, ny);
            if (!norm) {
                nx = 0;
                ny = -1;
            }
            else {
                nx /= norm;
                ny /= norm;
                if (ny > 0) {
                    nx = -nx;
                    ny = -ny;
                }
            }
            for (const side of [1, -1]) {
                const x = point.x + nx * lift * side, y = point.y + ny * lift * side;
                if (free(x, y)) {
                    placement = { x, y };
                    break;
                }
            }
            if (placement)
                break;
        }
        if (!placement) {
            label.remove();
            continue;
        }
        taken.push({left: placement.x - width / 2, right: placement.x + width / 2,
            top: placement.y - height / 2, bottom: placement.y + height / 2});
        label.setAttribute('x', String(placement.x));
        label.setAttribute('y', String(placement.y));
    }
}
// Conflicts are written in clear at the top of the graph, with the message the
// server produced and the layer it concerns. No green "shapes OK" banner: an
// absent diagnosis is not a state worth inventing.
function renderDiagnostics() {
    let banner = document.getElementById('meta-diagnostics');
    const work = document.getElementById('meta-work');
    const err = document.getElementById('meta-error');
    if (err && work && err.parentElement !== work)
        work.append(err);
    if (!banner) {
        banner = el('div', 'meta-diagnostics');
        banner.id = 'meta-diagnostics';
        banner.setAttribute('role', 'status');
        work?.prepend(banner);
    }
    else if (work && banner.parentElement !== work) {
        work.prepend(banner);
    }
    banner.replaceChildren();
    const diagnostics = model?.diagnostics || [];
    const errors = diagnostics.filter(item => item.severity === 'error');
    const warnings = diagnostics.filter(item => item.severity !== 'error');
    const items = [...errors, ...warnings];
    banner.hidden = !items.length;
    if (!items.length)
        return;
    const elementName = id => (model.elements || []).find(item => item.id === id)?.name
        || (model.groups || []).find(item => item.id === id)?.name || '';
    for (const item of items) {
        const line = el('p', 'meta-conflict' + (item.severity === 'error' ? '' : ' warning'));
        const name = elementName(item.element_id);
        if (name) {
            line.dataset.element = item.element_id;
            line.append(el('strong', '', name), document.createTextNode(' · ' + item.message));
        }
        else
            line.textContent = item.message;
        banner.append(line);
    }
}
function renderShapeStatus() {
    const pill = document.getElementById('meta-shape-status');
    if (!pill)
        return;
    const errors = (model?.diagnostics || []).filter(item => item.severity === 'error');
    pill.textContent = errors.length
        ? `${errors.length} shape ${errors.length === 1 ? 'error' : 'errors'}`
        : 'shapes OK';
    pill.classList.toggle('has-errors', errors.length > 0);
}
function renderParamCount() {
    const pill = document.getElementById('meta-param-count');
    if (!pill)
        return;
    const total = computeParamCount(model);
    pill.textContent = formatParamCount(total);
    pill.title = `${total.toLocaleString()} parameters in current scope`;
}
function renderBreadcrumbs() {
    const nav = document.getElementById('meta-breadcrumbs');
    if (!nav || !model)
        return;
    nav.replaceChildren();
    nav.onpointerdown = ev => ev.stopPropagation();
    const scope = String(model.scope || '');
    const inGroup = scope.startsWith('group:');
    const rootTab = (model.method_tabs || [])[0]?.name || 'forward';
    const rootScope = 'method:' + rootTab;
    const rootLabel = `${model.name || 'Model'} · ${inGroup ? rootTab : (scope.replace(/^method:/, '') || rootTab)}`;
    if (inGroup) {
        const backBtn = button(rootLabel, () => openScope(rootScope));
        backBtn.className = 'meta-crumb-link';
        backBtn.title = `Return to ${rootLabel}`;
        const sep = el('span', 'meta-crumb-sep', '›');
        sep.setAttribute('aria-hidden', 'true');
        const groupId = scope.slice('group:'.length);
        const groupDef = (model.groups || []).find(g => g.id === groupId);
        const current = el('span', 'meta-crumb-current', scope);
        if (groupDef?.name)
            current.title = groupDef.name;
        nav.append(backBtn, sep, current);
    }
    else {
        nav.append(el('span', 'meta-crumb-current', rootLabel));
    }
}
const CODE_HELPER_CLASSES = new Set([
    'ReshapeOp', 'TransposeOp', 'SplitHeadsOp', 'MergeHeadsOp',
    'AddOp', 'MultiplyOp', 'ScaleOp', 'MatMulOp',
    'RoPEOp', 'CausalMaskOp', 'ConcatenateOp', 'CrossEntropyOp',
]);
let showCodeHelpers = false;
function filterModelSource(source, showHelpers) {
    if (!source || showHelpers)
        return source;
    const rawLines = source.split('\n');
    const kept = [];
    let skippingClass = false;
    for (const line of rawLines) {
        if (skippingClass) {
            if (line === '' || /^\s/.test(line))
                continue;
            skippingClass = false;
        }
        if (/^# Generated by graphimo-pytorch\b/.test(line) || /^# graphimo-/.test(line))
            continue;
        const classMatch = line.match(/^class\s+([A-Za-z_][A-Za-z0-9_]*)\(nn\.Module\):/);
        if (classMatch && CODE_HELPER_CLASSES.has(classMatch[1])) {
            skippingClass = true;
            continue;
        }
        if (line === '' && kept.length && kept[kept.length - 1] === '')
            continue;
        kept.push(line);
    }
    while (kept.length && kept[0] === '')
        kept.shift();
    while (kept.length && kept[kept.length - 1] === '')
        kept.pop();
    return kept.join('\n');
}
function elementCodeMatchers(element) {
    if (!element)
        return null;
    const tokens = new Set();
    if (element.name) {
        tokens.add(`__${element.name}`);
        tokens.add(`v_${element.name}`);
        tokens.add(element.name);
    }
    if (element.id)
        tokens.add(element.id);
    if (!tokens.size)
        return null;
    const escaped = [...tokens].map(t => t.replace(/[.*+?^${}()|[\]\\]/g, '\\$&'));
    return new RegExp(`(?:^|[^A-Za-z0-9_])(?:${escaped.join('|')})(?:$|[^A-Za-z0-9_])`);
}
function elementsForCodeLine(lineText) {
    if (!lineText || !model?.elements?.length)
        return [];
    const primary = [];
    const secondary = [];
    for (const element of model.elements) {
        const re = elementCodeMatchers(element);
        if (!re || !re.test(lineText))
            continue;
        const primaryTokens = [];
        if (element.name) {
            primaryTokens.push(`self.__${element.name}`, `self.${element.name}`, `v_${element.name} =`);
        }
        if (element.id) {
            primaryTokens.push(`self.__${element.id}`, `self.${element.id}`, `v_${element.id} =`, element.id);
        }
        const isPrimary = primaryTokens.some(tok => lineText.includes(tok));
        if (isPrimary)
            primary.push(element.id);
        else
            secondary.push(element.id);
    }
    return primary.length ? primary : secondary;
}
function highlightCodeForElement(elementId, projectedElement = null) {
    const pane = document.getElementById('meta-code-pane');
    if (!pane)
        return;
    const rows = pane.querySelectorAll('.meta-code-line');
    for (const row of rows)
        row.classList.remove('is-highlighted');
    const element = projectedElement || (model?.elements || []).find(item => item.id === elementId);
    const re = elementCodeMatchers(element);
    if (!re)
        return;
    let firstMatch = null;
    for (const row of rows) {
        const text = row.dataset.codeLine ?? row.textContent ?? '';
        if (re.test(text)) {
            row.classList.add('is-highlighted');
            if (!firstMatch)
                firstMatch = row;
        }
    }
    if (firstMatch && typeof firstMatch.scrollIntoView === 'function')
        firstMatch.scrollIntoView({ behavior: 'smooth', block: 'nearest' });
}
function setCodeHoveredElements(ids) {
    const idSet = new Set(ids);
    const nodes = $('meta-nodes');
    if (!nodes)
        return;
    for (const card of nodes.children)
        card.classList.toggle('is-code-hovered', idSet.has(card.dataset.element));
}
function renderCodePane() {
    const pane = document.getElementById('meta-code-pane');
    if (!pane)
        return;
    pane.replaceChildren();
    const head = el('div', 'meta-code-pane-head');
    const titleWrap = el('div', 'meta-code-pane-title');
    const title = el('strong', '', 'PyTorch nn.Module');
    const source = model?.generated_source || '';
    const displayedSource = filterModelSource(source, showCodeHelpers);
    const lines = displayedSource ? displayedSource.split('\n') : [];
    const meta = el('span', 'meta-small', lines.length ? `${lines.length} lines` : 'Empty');
    titleWrap.append(title, meta);
    const actions = el('div', 'meta-code-pane-actions');
    const helpersBtn = button(showCodeHelpers ? 'Hide helpers' : 'Show helpers', () => {
        showCodeHelpers = !showCodeHelpers;
        renderCodePane();
    }, !source);
    helpersBtn.id = 'meta-code-pane-helpers';
    helpersBtn.className = 'meta-code-toggle-btn';
    helpersBtn.setAttribute('aria-pressed', String(showCodeHelpers));
    const copyBtn = button('Copy code', async () => {
        if (!source)
            return;
        try {
            await navigator.clipboard.writeText(source);
            copyBtn.textContent = 'Copied';
        }
        catch {
            const fallback = document.createElement('textarea');
            fallback.value = source;
            fallback.style.position = 'fixed';
            fallback.style.opacity = '0';
            document.body.append(fallback);
            fallback.select();
            const copied = document.execCommand('copy');
            fallback.remove();
            copyBtn.textContent = copied ? 'Copied' : 'Copy failed';
        }
        setTimeout(() => {
            if (copyBtn.isConnected)
                copyBtn.textContent = 'Copy code';
        }, 1600);
    }, !source);
    copyBtn.title = 'Copies the complete source, including hidden helpers';
    copyBtn.id = 'meta-code-pane-copy';
    copyBtn.className = 'meta-code-copy-btn';
    actions.append(helpersBtn, copyBtn);
    head.append(titleWrap, actions);
    const body = el('div', 'meta-code-pane-body');
    if (!source) {
        body.append(el('p', 'meta-small meta-code-empty', 'No generated PyTorch source yet.'));
    }
    else {
        const list = el('div', 'meta-code-lines');
        list.setAttribute('role', 'region');
        list.setAttribute('aria-label', 'Generated nn.Module source');
        list.addEventListener('pointerleave', () => setCodeHoveredElements([]));
        for (let i = 0; i < lines.length; i++) {
            const lineText = lines[i];
            const row = el('div', 'meta-code-line');
            row.dataset.codeLine = lineText;
            const ln = el('span', 'meta-code-ln', String(i + 1));
            ln.setAttribute('aria-hidden', 'true');
            const src = el('span', 'meta-code-src');
            highlightPythonLine(lineText, src);
            row.append(ln, src);
            const syncHover = () => setCodeHoveredElements(elementsForCodeLine(lineText));
            row.addEventListener('pointerenter', syncHover);
            row.addEventListener('click', syncHover);
            list.append(row);
        }
        body.append(list);
    }
    pane.append(head, body);
    if (selected)
        highlightCodeForElement(selected);
}
function renderFamilyLegend() {
    const legend = el('div', 'meta-family-legend');
    legend.setAttribute('aria-label', 'Layer families');
    legend.append(el('span', 'meta-small', 'Families'));
    for (const [family, label] of META_FAMILY_LABELS) {
        const key = el('span', 'meta-family-key');
        key.dataset.family = family;
        key.append(el('i', 'meta-family-swatch'), el('span', '', label));
        legend.append(key);
    }
    return legend;
}
function render(fit = false) {
    const left = $('meta-left'), right = $('meta-right'), world = $('meta-world'), nodes = $('meta-nodes');
    hideEdgeTooltip();
    left.replaceChildren();
    right.replaceChildren();
    nodes.replaceChildren();
    $('meta-skip-connections').hidden = !(model.edges || []).length;
    $('meta-group-shortcut').hidden = true;
    $('meta-group-shortcut').classList.add('hidden');
    $('meta-title').textContent = model.name + ' · ' + model.scope;
    $('meta-error').textContent = '';
    renderShapeStatus();
    renderParamCount();
    renderDiagnostics();
    renderBreadcrumbs();
    renderCodePane();
    syncCodePaneVisibility($('meta-work').classList.contains('has-right-drawer'));
    if (model.unavailable) {
        left.append(el('p', '', 'Addon unavailable. State retained.'));
        return;
    }
    $('meta-materialized').textContent = model.materialized ? 'Python synchronized' : 'Draft · materialize to update Python';
    $('meta-materialized').className = model.materialized ? 'meta-ok' : 'notice';
    $('meta-undo').disabled = !model.can_undo;
    $('meta-redo').disabled = !model.can_redo;
    $('meta-materialize').disabled = model.materialized || model.diagnostics?.some(d => d.severity === 'error');
    const scope = el('select');
    for (const m of model.method_tabs || []) {
        const option = el('option', '', 'Method: ' + m.name);
        option.value = 'method:' + m.name;
        option.selected = model.scope === option.value || model.scope === m.name;
        scope.append(option);
    }
    for (const g of model.groups || []) {
        const option = el('option', '', 'Group: ' + g.name);
        option.value = 'group:' + g.id;
        option.selected = model.scope === option.value;
        scope.append(option);
    }
    scope.onchange = () => openScope(scope.value);
    left.append(el('h4', '', 'Scope'), scope);
    const nestedGroups = new Map();
    for (const element of model.elements || []) {
        if (!element.group_id || nestedGroups.has(element.group_id))
            continue;
        const definition = (model.groups || []).find(group => group.id === element.group_id);
        nestedGroups.set(element.group_id, {
            name: element.name || definition?.name || 'group',
            groupName: definition?.name || element.name || 'group',
        });
    }
    if (nestedGroups.size && !String(model.scope || '').startsWith('group:')) {
        const [groupId, group] = nestedGroups.entries().next().value;
        const shortcut = $('meta-group-shortcut');
        const shortcutTarget = /layers?$/i.test(group.name.trim()) ? group.name : `${group.name} layers`;
        shortcut.textContent = `View ${shortcutTarget}`;
        shortcut.setAttribute('aria-label', `Open layer graph · ${group.name}`);
        shortcut.title = `Inspect ${group.groupName} (${group.name}) layers`;
        shortcut.onclick = () => openScope('group:' + groupId);
        shortcut.hidden = false;
        shortcut.classList.remove('hidden');
    }
    const paletteCount = (model.palette || []).length + (model.group_templates || []).length;
    const tabs = el('div', 'meta-left-tabs');
    tabs.setAttribute('role', 'tablist');
    tabs.setAttribute('aria-label', 'MetaBlock library');
    const layerTab = button(`Layers · ${paletteCount}`, () => activateLibraryTab('layers'));
    layerTab.id = 'meta-tab-layers';
    layerTab.setAttribute('role', 'tab');
    layerTab.setAttribute('aria-controls', 'meta-panel-layers');
    const parameterTab = button(`Parameters · ${(model.external_parameters || []).length}`, () => activateLibraryTab('parameters'));
    parameterTab.id = 'meta-tab-parameters';
    parameterTab.setAttribute('role', 'tab');
    parameterTab.setAttribute('aria-controls', 'meta-panel-parameters');
    tabs.append(layerTab, parameterTab);
    const layerPanel = el('section', 'meta-left-panel');
    layerPanel.id = 'meta-panel-layers';
    layerPanel.setAttribute('role', 'tabpanel');
    layerPanel.setAttribute('aria-labelledby', layerTab.id);
    const parameterPanel = el('section', 'meta-left-panel');
    parameterPanel.id = 'meta-panel-parameters';
    parameterPanel.setAttribute('role', 'tabpanel');
    parameterPanel.setAttribute('aria-labelledby', parameterTab.id);
    function activateLibraryTab(tab) {
        libraryTab = tab;
        for (const [name, control, panel] of [
            ['layers', layerTab, layerPanel], ['parameters', parameterTab, parameterPanel],
        ]) {
            const active = name === tab;
            control.setAttribute('aria-selected', String(active));
            control.tabIndex = active ? 0 : -1;
            panel.hidden = !active;
        }
    }
    left.append(tabs, layerPanel, parameterPanel);
    layerPanel.append(el('h4', 'meta-palette-heading', 'Add a layer'));
    const search = el('input');
    search.id = 'meta-search';
    search.type = 'search';
    search.value = paletteSearch;
    search.placeholder = 'Search components…';
    search.setAttribute('aria-label', 'Search components');
    const catTabs = el('div', 'meta-category-tabs');
    catTabs.setAttribute('role', 'tablist');
    catTabs.setAttribute('aria-label', 'Component categories');
    const catButtons = new Map();
    for (const cat of META_PALETTE_CATEGORIES) {
        const b = button(cat.label, () => {
            paletteCategory = cat.id;
            for (const [id, btn] of catButtons)
                btn.setAttribute('aria-selected', String(id === paletteCategory));
            renderPalette();
        });
        b.setAttribute('role', 'tab');
        b.setAttribute('aria-selected', String(cat.id === paletteCategory));
        catButtons.set(cat.id, b);
        catTabs.append(b);
    }
    layerPanel.append(search, catTabs);
    const palette = el('div', 'meta-palette');
    function makePaletteChip(label, family, onClick, tooltip = label) {
        const chip = el('button', 'meta-palette-chip');
        chip.type = 'button';
        chip.title = tooltip;
        const dot = el('span', 'meta-chip-dot');
        dot.dataset.family = family;
        dot.setAttribute('aria-hidden', 'true');
        const name = el('span', 'meta-chip-name', label);
        chip.append(dot, name);
        chip.onclick = onClick;
        return chip;
    }
    function renderPalette() {
        palette.replaceChildren();
        const query = paletteSearch.trim().toLowerCase();
        const items = [];
        for (const item of model.palette || []) {
            if (paletteCategory !== 'All' && paletteItemCategory(item.kind) !== paletteCategory)
                continue;
            const label = paletteLabel(item.kind);
            if (query && !item.kind.toLowerCase().includes(query) && !label.toLowerCase().includes(query))
                continue;
            const tooltip = label !== item.kind ? `${label} (${item.kind})` : item.kind;
            items.push(makePaletteChip(label, metaFamily(item.kind), () => intent('add_element', { kind: item.kind }), tooltip));
        }
        for (const g of model.group_templates || []) {
            if (paletteCategory !== 'All' && paletteCategory !== 'Blocks')
                continue;
            if (query && !g.name.toLowerCase().includes(query) && !'group'.includes(query))
                continue;
            items.push(makePaletteChip('Group · ' + g.name, 'composite', () => intent('add_group_instance', { group_id: g.id })));
        }
        if (!items.length) {
            palette.append(el('p', 'meta-small', 'No matching components.'));
            return;
        }
        for (let index = 0; index < items.length; index += 2) {
            const row = el('div', 'meta-palette-row');
            row.append(items[index]);
            if (items[index + 1]) row.append(items[index + 1]);
            palette.append(row);
        }
    }
    search.oninput = () => {
        paletteSearch = search.value;
        renderPalette();
    };
    renderPalette();
    async function quickAddCustom(kind) {
        const beforeIds = new Set((model?.elements || []).map(item => item.id));
        await intent('add_element', { kind });
        const created = (model?.elements || []).find(item => !beforeIds.has(item.id) && item.kind === kind);
        if (created) {
            selected = created.id;
            updateFocusControl();
            render();
            showMetaDrawer('inspector');
        }
    }
    const customActions = el('div', 'meta-custom-actions');
    const addCustomActBtn = button('+ Custom nonlinearity', () => quickAddCustom('custom_activation'));
    addCustomActBtn.classList.add('meta-custom-add-btn');
    const addCustomLayerBtn = button('+ Custom layer', () => quickAddCustom('custom_layer'));
    addCustomLayerBtn.classList.add('meta-custom-add-btn');
    customActions.append(addCustomActBtn, addCustomLayerBtn);
    layerPanel.append(
        customActions,
        palette,
        el('div', 'meta-palette-hint sr-only', 'Scroll to explore every layer and group'),
    );
    parameterPanel.append(el('h4', 'meta-parameters-heading', 'Model parameters'),
        el('p', 'meta-small', 'Shared configuration used by linked layers and repeated groups.'));
    for (const p of model.external_parameters || [])
        parameter(parameterPanel, p.name, p.default, value => intent('set_model_parameter', { name: p.id, value }));
    activateLibraryTab(libraryTab);
    const pos = depthPositions();
    const elementById = new Map((model.elements || []).map(element => [element.id, element]));
    let maxX = 500, maxY = 400;
    for (const e of model.elements || []) {
        const p = pos[e.id], card = el('article', 'meta-layer' + (selected === e.id ? ' active' : ''));
        card.dataset.element = e.id;
        const vertical = !!lastLayoutMeta?.verticalFlow;
        const inputSides = (e.inputs || []).map((_, index) => inputPortSide(model, pos, e, index, vertical));
        const sharesInputSide = inputSides.length > 1 && inputSides.every(side => side === inputSides[0]);
        const upstreamKinds = (model.edges || [])
            .filter(edge => edge.target.element_id === e.id)
            .map(edge => elementById.get(edge.source.element_id)?.kind);
        const joinsQueryAndKey = e.kind === 'matmul'
            && upstreamKinds.includes('scale') && upstreamKinds.includes('transpose');
        card.classList.toggle('multi-input', sharesInputSide && joinsQueryAndKey);
        card.classList.toggle('single-io', (e.inputs || []).length <= 1 && (e.outputs || []).length <= 1);
        card.classList.toggle('focus-hidden', !!focusIds && !focusIds.has(e.id));
        const nodeType = metaNodeType(e);
        card.dataset.family = e.group_id ? 'composite' : metaFamily(e.kind);
        card.dataset.kind = e.kind;
        card.dataset.nodeType = nodeType;
        card.style.left = p.x + 'px';
        card.style.top = p.y + 'px';
        const head = el('div', 'layer-head');
        // The family is painted on the block (inner band + veil). The old role
        // glyph stays in the DOM, clipped, the way the canvas keeps its state
        // words for assistive tech: nothing about it is drawn any more.
        const mark = el('span', 'role-mark sr-only');
        mark.append(icon('metablock'));
        if (nodeType === 'op') {
            card.title = `${e.name} (${e.kind})`;
            card.setAttribute('aria-label', e.name);
            head.append(
                mark,
                el('span', 'layer-name sr-only', e.name),
                el('span', 'meta-op-glyph', META_OP_SYMBOLS[e.kind] || e.kind),
            );
        }
        else if (nodeType === 'io') {
            head.append(
                mark,
                el('span', 'meta-io-arrow', e.kind === 'input' ? '\u2192' : '\u2190'),
                el('span', 'layer-name meta-layer-title', e.name),
            );
        }
        else if (nodeType === 'activation') {
            const label = e.kind === 'custom_activation'
                ? (elementParam(e, 'label') || e.name)
                : (META_ACTIVATION_LABELS[e.kind] || e.name);
            head.append(mark, el('span', 'layer-name meta-layer-title', label));
        }
        else {
            const label = e.kind === 'custom_layer'
                ? (elementParam(e, 'label') || e.name)
                : e.name;
            head.append(mark, el('span', 'layer-name meta-layer-title', label));
        }
        head.title = nodeType === 'op' || nodeType === 'activation' ? `${e.name} (${e.kind})` : e.kind;
        const repeat = Number(e.repeat);
        if (e.kind === 'group_instance' && repeat > 1) {
            const badge = el('span', 'meta-repeat-badge', '\u00d7' + repeat);
            badge.title = `Repeated ${repeat} times`;
            head.append(badge);
        }
        if (e.group_id) {
            const open = el('button', 'meta-open-group', 'Open');
            const groupName = e.name || 'group';
            // "layers" already names the container: do not write "layers layers".
            const target = /layer/i.test(groupName) ? groupName : `${groupName} layers`;
            open.title = `Open ${target} ↗`;
            open.setAttribute('aria-label', `Open ${target} graph`);
            open.onpointerdown = ev => ev.stopPropagation();
            open.onclick = ev => {
                ev.stopPropagation();
                openScope('group:' + e.group_id);
            };
            head.append(open, expansionButton([e.id], e.name));
            card.ondblclick = ev => {
                ev.stopPropagation();
                openScope('group:' + e.group_id);
            };
        }
        else {
            card.ondblclick = ev => {
                ev.stopPropagation();
                zoomToLayer(e.id, 1.4);
            };
        }
        const dimsSummary = layerDimsSummary(e);
        const visualLabel = head.querySelector('.meta-layer-title')?.textContent || e.name;
        const visual = byhandNode(e, nodeType, visualLabel, dimsSummary);
        head.prepend(visual);
        card.append(head);
        card.tabIndex = 0;
        card.setAttribute('role', 'button');
        card.setAttribute('aria-label', `${e.name} (${e.kind})`);
        card.onkeydown = event => {
            if (event.target !== card) return;
            if (event.key === 'Enter' || event.key === ' ') {
                event.preventDefault(); event.stopPropagation();
                if (event.key === 'Enter' && e.group_id) openScope('group:' + e.group_id);
                else card.click();
            }
        };

        if (dimsSummary) {
            const dimsEl = el('div', 'layer-dims', dimsSummary);
            dimsEl.title = dimsSummary;
            card.append(dimsEl);
        }
        const detailEl = buildLayerDetail(e, nodeType);
        if (detailEl)
            card.append(detailEl);
        head.onpointerdown = ev => {
            if (ev.button !== 0)
                return;
            head.setPointerCapture(ev.pointerId);
            gesture = { id: e.id, x: ev.clientX, y: ev.clientY, origin: { x: parseFloat(card.style.left), y: parseFloat(card.style.top) }, card, moved: false };
        };
        head.onpointermove = ev => {
            if (gesture?.id !== e.id)
                return;
            if (!gesture.moved && Math.hypot(ev.clientX - gesture.x, ev.clientY - gesture.y) < 4) return;
            gesture.moved = true;
            const q = { x: Math.max(0, gesture.origin.x + (ev.clientX - gesture.x) / cameraScale), y: Math.max(0, gesture.origin.y + (ev.clientY - gesture.y) / cameraScale) };
            pos[e.id] = q;
            card.style.left = q.x + 'px';
            card.style.top = q.y + 'px';
            redrawEdges();
        };
        head.onpointerup = () => {
            const moved = gesture?.id === e.id && gesture.moved;
            gesture = null;
            if (!moved) return;
            model.layout = { ...(model.layout || {}), [e.id]: { ...pos[e.id] } };
            request('meta/layout', { id: model.id, scope: model.scope, element: e.id, ...pos[e.id] }).catch(err => onChange(err.message, true));
        };
        card.onclick = () => {
            clearLayerFocus();
            selected = e.id;
            childSelection = null;
            updateFocusControl();
            for (const c of nodes.children)
                c.classList.toggle('active', c.dataset.element === selected);
            redrawEdges();
            renderInspector(right);
            highlightCodeForElement(selected);
        };
        const topInputs = [], bottomOutputs = [];
        for (let index = 0; index < Math.max(1, e.inputs.length, e.outputs.length); index++) {
            const inputPort = e.inputs[index], outputPort = e.outputs[index];
            // If a terminal input is fed from a branch on the right, put its
            // socket on the right edge too. This lets a value branch enter its
            // merge vertically without routing around the whole operator graph.
            const verticalPort = !!lastLayoutMeta?.verticalFlow;
            const inputSide = inputPort ? inputPortSide(model, pos, e, index, verticalPort) : (verticalPort ? 'top' : 'left');
            const inputFromRight = inputSide === 'right';
            const inputVisible = !!inputPort && inputSide !== 'top';
            const outputSide = outputPort ? outputPortSide(model, pos, e, index, verticalPort) : (verticalPort ? 'bottom' : 'right');
            const outputAtBottom = !!outputPort && outputSide === 'bottom';
            const outputFromLeft = !!outputPort && outputSide === 'left';
            const outputVisible = !!outputPort && !outputAtBottom;
            if (inputPort && inputSide === 'top') topInputs.push({ port: inputPort });
            if (outputAtBottom) bottomOutputs.push({ port: outputPort });
            if (!inputVisible && !outputVisible) continue;
            const ports = el('div', 'port-row'
                + (inputFromRight ? ' incoming-right' : '')
                + (outputFromLeft ? ' outgoing-left' : ''));
            for (const k of ['in', 'out']) {
                const port = (k === 'in' ? e.inputs : e.outputs)[index];
                const visible = k === 'in' ? inputVisible : outputVisible;
                if (!port || !visible) {
                    // A left-facing output occupies the first grid track. Do
                    // not leave an empty input in that track and push its
                    // socket back toward the card center.
                    if (k === 'in' && outputFromLeft) continue;
                    if (!(inputFromRight && k === 'out')) ports.append(el('div', 'port'));
                    continue;
                }
                const row = el('div', 'port ' + (k === 'in' ? 'input' : 'output')
                    + (inputFromRight && k === 'in' ? ' incoming-right' : '')
                    + (outputFromLeft && k === 'out' ? ' outgoing-left' : '')
                );
                const h = portHandle(e, k, port);
                row.append(portName(port, k === 'in' ? 'Input' : 'Output'), h);
                ports.append(row);
            }
            card.append(ports);
        }
        for (const [slot, { port }] of topInputs.entries()) {
            const socket = el('div', 'meta-top-socket');
            socket.style.left = `${((slot + 1) / (topInputs.length + 1)) * 100}%`;
            socket.append(portName(port, 'Input'), portHandle(e, 'in', port));
            card.append(socket);
        }
        for (const { port } of bottomOutputs) {
            const outlet = el('div', 'meta-bottom-socket');
            outlet.append(portName(port, 'Output'), portHandle(e, 'out', port));
            card.append(outlet);
        }
        const shapeText = shapeVariantsText(e);
        if (bottomOutputs.length && shapeText.length)
            card.classList.add('has-bottom-socket');
        if (shapeText.length) {
            const shape = el('div', 'layer-shape');
            const dims = el('span', 'shape-dims', shapeText.join(' | '));
            dims.title = shapeText.join(' | ');
            shape.append(el('span', 'shape-key sr-only', 'shape'), document.createTextNode(' '), dims);
            card.append(shape);
        }
        if (e.group_id) {
            const frame = renderExpansion([e.id], e.group_id, model.scope.startsWith('group:') ? [model.scope.slice(6)] : []);
            if (frame) card.append(frame);
        }
        nodes.append(card);
        maxX = Math.max(maxX, p.x + card.offsetWidth);
        maxY = Math.max(maxY, p.y + card.offsetHeight);
    }
    layoutExpandedGraphs();
    const measured = measureCardSizes();
    const refined = depthPositions(measured);
    maxX = 500;
    maxY = 400;
    for (const card of nodes.children) {
        const next = refined[card.dataset.element];
        if (next) {
            card.style.left = next.x + 'px';
            card.style.top = next.y + 'px';
            maxX = Math.max(maxX, next.x + card.offsetWidth);
            maxY = Math.max(maxY, next.y + card.offsetHeight);
        }
    }
    world.style.width = maxX + 'px';
    world.style.height = maxY + 'px';
    $('meta-edges').setAttribute('width', maxX);
    $('meta-edges').setAttribute('height', maxY);
    requestAnimationFrame(fit ? fitLayers : redrawEdges);
    renderInspector(right);
    if (childSelection) highlightCodeForElement(childSelection.element.id, childSelection.element);
}
function buildLayerDetail(e, nodeType) {
    if (nodeType !== 'linear' && e.kind !== 'embedding' && nodeType !== 'norm' && nodeType !== 'activation' && nodeType !== 'composite')
        return null;
    const lines = [];
    const paramCount = computeElementParamCount(e);
    if (paramCount > 0)
        lines.push(formatParamCount(paramCount));
    const inShapes = [...new Set((model?.edges || [])
        .filter(edge => edge.target.element_id === e.id)
        .map(edge => shapeDimsText(edge.shape))
        .filter(Boolean))];
    const outShapes = shapeVariantsText(e);
    if (inShapes.length && outShapes.length)
        lines.push(`${inShapes.join(', ')} \u2192 ${outShapes.join(' | ')}`);
    else if (outShapes.length)
        lines.push(`out: ${outShapes.join(' | ')}`);
    else if (e.kind === 'linear') {
        const inF = elementParam(e, 'in_features'), outF = elementParam(e, 'out_features');
        if (inF !== undefined && outF !== undefined)
            lines.push(`W: ${outF}\u00d7${inF}`);
    }
    else if (e.kind === 'embedding') {
        const numE = elementParam(e, 'num_embeddings'), dim = elementParam(e, 'embedding_dim');
        if (numE !== undefined && dim !== undefined)
            lines.push(`table: ${numE}\u00d7${dim}`);
    }
    else if (e.kind === 'custom_activation') {
        const expr = elementParam(e, 'expression');
        if (expr)
            lines.push(String(expr));
    }
    else if (nodeType === 'activation') {
        lines.push(e.kind);
    }
    else if (nodeType === 'composite') {
        const repeat = Math.max(1, Number(e.repeat) || 1);
        lines.push(repeat > 1 ? `${e.group_id} (\u00d7${repeat})` : (e.group_id || e.kind));
    }
    if (!lines.length)
        return null;
    const detail = el('div', 'meta-layer-detail');
    for (const line of lines) {
        const row = el('span', 'meta-layer-detail-line', line);
        row.title = line;
        detail.append(row);
    }
    return detail;
}
function shapeLabel(value) {
    if (!value) return '';
    const shape = Array.isArray(value) ? value : value.shape;
    if (!Array.isArray(shape)) return String(value);
    const dimensions = shape.map(item => typeof item === 'object' && item !== null ? item.expr ?? '?' : item);
    const dtype = !Array.isArray(value) && value.dtype ? ` · ${String(value.dtype).replace(/^torch\./, '')}` : '';
    return `shape ${dimensions.join(' × ')}${dtype}`;
}
function defaultInspectInput(modelView) {
    const input = modelView.outer?.inputs?.[0] || {};
    const parameters = new Map((modelView.external_parameters || []).map(parameter => [
        parameter.id || parameter.name,
        parameter.default,
    ]));
    const shape = Array.isArray(input.shape) && input.shape.length
        ? input.shape.map((dimension, index) => {
            if (Number.isInteger(dimension) && dimension > 0) return dimension;
            if (dimension === 'batch') return 2;
            const configured = parameters.get(dimension);
            return Number.isInteger(configured) && configured > 0 ? configured : index === 0 ? 2 : 1;
        })
        : [2, 4];
    return { shape, dtype: input.dtype || 'float32' };
}
async function inspectLiveModel() {
    const suggested = defaultInspectInput(model);
    const shape = await ask({ title: 'Input shape (JSON array)', value: JSON.stringify(suggested.shape), confirmLabel: 'Next' });
    if (!shape)
        return;
    const dtype = await ask({ title: 'Input dtype', value: suggested.dtype, confirmLabel: 'Next' });
    if (!dtype)
        return;
    const torchlens = Boolean(await ask({ title: 'Attempt TorchLens tracing?', message: 'Optional package; cancel to inspect without TorchLens.', confirmLabel: 'Trace with TorchLens' }));
    try {
        const result = await request('meta/inspect', { id: model.id, instance: owner, options: { shape: JSON.parse(shape), dtype, torchlens } });
        showCodeDocument('Live model inspection', JSON.stringify(result, null, 2), 'graphimo-runtime-inspection.json');
    }
    catch (e) {
        onChange(e.message, true);
    }
}
function renderInspector(right) {
    right.replaceChildren();
    if (childSelection) {
        const { element, scope } = childSelection;
        right.append(el('h4', '', 'Layer'), el('strong', '', element.name),
            el('p', 'meta-small', element.kind),
            el('p', 'meta-small', 'Open this group scope to edit its shared definition.'),
            button('Open scope to edit', () => openScope(scope)));
        return;
    }
    const e = model.elements?.find(x => x.id === selected);
    if (e) {
        right.append(el('h4', '', 'Layer'), el('strong', '', e.name), el('p', 'meta-small', e.kind));
        for (const p of e.parameters || []) {
            const plainText = p.type === 'str' && (e.kind === 'custom_activation' || e.kind === 'custom_layer');
            parameter(right, p.name + (p.binding ? ' → ' + p.binding : ''), p.value, value => e.group_id ? intent('set_group_repeat', { instance_id: e.id, repeat: value }) : intent('set_element_parameter', { element_id: e.id, parameter: p.name, value }), !!p.binding, plainText);
        }
        if (e.output_shape)
            right.append(el('h4', '', 'Inferred shape'), el('p', 'meta-small', shapeLabel(e.output_shape)));
        right.append(button('Zoom to layer', () => zoomToLayer(e.id, 1.4)));
        if (!e.group_id) {
            right.append(button('Rename', async () => {
                const name = await ask({ title: 'Rename layer', value: e.name, confirmLabel: 'Rename' });
                if (name)
                    intent('rename_element', { element_id: e.id, name });
            }));
        }
        right.append(button('Delete layer', async () => {
            if (await ask({ title: 'Delete selected layer?', confirmLabel: 'Delete layer', danger: true })) {
                selected = null;
                updateFocusControl();
                intent(e.group_id ? 'delete_group_instance' : 'delete_element', e.group_id ? { instance_id: e.id } : { element_id: e.id });
            }
        }));
        if (!model.scope.startsWith('group:') && e.outputs?.length) {
            right.append(button('Use as model output', async () => {
                const name = await ask({ title: 'Model output name', value: 'output', confirmLabel: 'Set output' });
                if (name)
                    intent('set_output', { name, element_id: e.id, port: e.outputs[0].name });
            }));
        }
    }
    else
        right.append(el('p', 'meta-small', 'Select a layer to edit its parameters. Connect output ports to input ports; click an edge to disconnect.'));
    right.append(el('h4', '', 'Model outputs'));
    for (const o of model.outer?.outputs || [])
        right.append(el('p', 'meta-small', `${o.name} ← ${o.endpoint?.element_id}.${o.endpoint?.port}`));
    right.append(el('h4', '', 'Validation'));
    if (!model.diagnostics?.length)
        right.append(el('p', 'meta-ok', 'Graph is valid.'));
    for (const d of model.diagnostics || [])
        right.append(el('div', 'meta-diagnostic', d.message));
    if (model.generated_source) {
        const b = button('View generated Python', () => {
            showCodeDocument('Generated PyTorch source', model.generated_source, 'graphimo-generated-model.py');
        });
        right.append(b);
    }
    if (owner) {
        right.append(el('h4', '', 'Runtime'), button('Run outer model block', async () => {
            try {
                const rootOwner = typeof owner === 'string' ? owner.split('/')[0] : owner.owner;
                await request('run', { id: rootOwner, force: true });
                $('meta-dialog').close();
                await refreshRoot();
            }
            catch (e) {
                onChange(e.message, true);
            }
        }), button('Inspect live model', inspectLiveModel));
    }
}
$('meta-close').onclick = () => $('meta-dialog').close();
$('meta-dialog').addEventListener('close', () => { viewRequestGeneration++; viewTargetId = null; resetExpansions(); hideEdgeTooltip(); });
$('meta-undo').onclick = () => edit('undo');
$('meta-redo').onclick = () => edit('redo');
$('meta-materialize').onclick = () => edit('materialize');
$('meta-inspect-live').onclick = inspectLiveModel;
$('meta-skip-connections').onfocus = () => {
    const button = $('meta-skip-connections');
    if (!button.matches(':focus-visible'))
        return;
    requestAnimationFrame(() => {
        if (!button.isConnected || document.activeElement !== button)
            return;
        const shell = document.querySelector('.meta-shell');
        const bounds = shell.getBoundingClientRect();
        const width = button.offsetWidth, height = button.offsetHeight;
        const maxLeft = Math.max(8, bounds.width - width - 8);
        const maxTop = Math.max(8, bounds.height - height - 8);
        const occupied = [...document.querySelectorAll(
            '.meta-layer:not(.focus-hidden), .meta-dialog .meta-pill, .meta-left:not(.hidden), .meta-right:not(.hidden)'
        )].filter(element => !element.hidden).map(element => element.getBoundingClientRect());
        const clamp = (value, max) => Math.max(8, Math.min(value, max));
        const horizontal = new Set([8, maxLeft]);
        const vertical = new Set([8, maxTop]);
        for (const box of occupied) {
            horizontal.add(clamp(box.left - bounds.left - width - 8, maxLeft));
            horizontal.add(clamp(box.right - bounds.left + 8, maxLeft));
            vertical.add(clamp(box.top - bounds.top - height - 8, maxTop));
            vertical.add(clamp(box.bottom - bounds.top + 8, maxTop));
        }
        const overlapArea = point => occupied.reduce((area, box) => {
            const x = Math.max(0, Math.min(bounds.left + point.left + width, box.right)
                - Math.max(bounds.left + point.left, box.left));
            const y = Math.max(0, Math.min(bounds.top + point.top + height, box.bottom)
                - Math.max(bounds.top + point.top, box.top));
            return area + x * y;
        }, 0);
        const placements = [...vertical].sort((a, b) => a - b).flatMap(top =>
            [...horizontal].sort((a, b) => a - b).map(left => ({ left, top }))
        ).map(point => ({...point, overlap: overlapArea(point)}));
        const placement = placements.find(point => point.overlap === 0)
            || placements.reduce((best, point) => point.overlap < best.overlap ? point : best);
        button.style.left = `${placement.left}px`;
        button.style.top = `${placement.top}px`;
    });
};
$('meta-skip-connections').onclick = () => {
    const renderedEdges = [...$('meta-edges').querySelectorAll('.edge-hit')];
    // SVG paint order is intentionally grouped into residual and main paths,
    // so DOM order can change with the layout. Keyboard order follows the
    // graph's stable edge order instead of whichever group was appended first.
    const firstEdge = (model.edges || []).map(edge =>
        renderedEdges.find(rendered => rendered.dataset.edgeId === edge.id)
    ).find(Boolean);
    if (firstEdge)
        firstEdge.focus();
    else
        onChange('This MetaBlock has no connections yet.', false);
};
$('meta-fit').onclick = fitByUser;
$('meta-zoom-out').onclick = () => setCameraScale(cameraScale / 1.2);
$('meta-zoom-in').onclick = () => setCameraScale(cameraScale * 1.2);
    $('meta-code-wrap').onclick = () => {
        const code = $('meta-code');
        const wrap = !code.classList.contains('wrap-lines');
        code.classList.toggle('wrap-lines', wrap);
        $('meta-code-wrap').setAttribute('aria-pressed', String(wrap));
        $('meta-code-wrap').textContent = `Wrap lines: ${wrap ? 'on' : 'off'}`;
    };
    $('meta-code-copy').onclick = async () => {
        const content = $('meta-code').textContent;
        try {
            await navigator.clipboard.writeText(content);
            $('meta-code-status').textContent = 'Copied to clipboard';
        }
        catch {
            const fallback = document.createElement('textarea');
            fallback.value = content;
            fallback.style.position = 'fixed';
            fallback.style.opacity = '0';
            document.body.append(fallback);
            fallback.select();
            const copied = document.execCommand('copy');
            fallback.remove();
            $('meta-code-status').textContent = copied ? 'Copied to clipboard' : 'Clipboard unavailable';
        }
    };
    $('meta-code-download').onclick = () => {
        const content = $('meta-code').textContent;
        const file = $('meta-code-download').dataset.filename || 'graphimo-source.txt';
        const mime = file.endsWith('.json') ? 'application/json' : 'text/x-python';
        const url = URL.createObjectURL(new Blob([content], {type: `${mime};charset=utf-8`}));
        const link = el('a');
        link.href = url;
        link.download = file;
        link.click();
        setTimeout(() => URL.revokeObjectURL(url), 1000);
        $('meta-code-status').textContent = `Downloaded ${file}`;
    };
    $('meta-code-close').onclick = () => $('meta-code-dialog').close();

const metaWork = $('meta-work');
bindByhandKeys(metaWork, {
    zoom: direction => setCameraScale(cameraScale * (direction > 0 ? 1.2 : 1 / 1.2)),
    fit: fitByUser,
    clear: () => { selected = null; pending = null; render(); },
    pan: key => { cameraInteraction++; if (key === 'ArrowLeft') cameraX -= 40; if (key === 'ArrowRight') cameraX += 40; if (key === 'ArrowUp') cameraY -= 40; if (key === 'ArrowDown') cameraY += 40; applyCamera(); },
});
metaWork.addEventListener('pointerdown', event => {
    if (event.button !== 0 || event.target.closest('.meta-layer, #meta-edges, .meta-left, .meta-right, .meta-code-pane, .meta-breadcrumbs, .meta-pill, .meta-divider, .meta-skip-connections'))
        return;
    panGesture = { pointerId: event.pointerId, x: event.clientX, y: event.clientY, cameraX, cameraY };
    cameraInteraction++;
    metaWork.setPointerCapture(event.pointerId);
    metaWork.classList.add('panning');
    event.preventDefault();
});
metaWork.addEventListener('pointermove', event => {
    if (panGesture?.pointerId !== event.pointerId)
        return;
    cameraX = panGesture.cameraX + event.clientX - panGesture.x;
    cameraY = panGesture.cameraY + event.clientY - panGesture.y;
    applyCamera();
});
function finishMetaPan(event) {
    if (panGesture?.pointerId !== event.pointerId)
        return;
    panGesture = null;
    metaWork.classList.remove('panning');
}
metaWork.addEventListener('pointerup', finishMetaPan);
metaWork.addEventListener('pointercancel', finishMetaPan);

window.addEventListener('resize', () => requestAnimationFrame(() => {
    syncCodePaneVisibility($('meta-work').classList.contains('has-right-drawer'));
    reflowMetaLayout();
    fitLayers();
}));

$('meta-code-toggle').onclick = () => {
    if (isDesktopWorkbench()) return;
    narrowCodeOpen = !narrowCodeOpen;
    if (narrowCodeOpen) setMetaDrawers({left: false, right: false});
    else syncCodePaneVisibility(false);
};
$('meta-library').onclick = () => toggleMetaDrawer('library', 'meta-left');
$('meta-inspector').onclick = () => toggleMetaDrawer('inspector', 'meta-right');
$('meta-library').title = 'Layer library';
$('meta-inspector').title = 'Layer inspector';

const metaDivider = $('meta-divider');
if (metaDivider) {
    let dividerDrag = null;
    const resizeCodePane = width => {
        const dialog = $('meta-dialog');
        const shell = dialog.querySelector('.meta-shell');
        const bounded = Math.round(Math.max(240, Math.min(shell.clientWidth - 280, width)));
        dialog.style.setProperty('--pane-width', `${bounded}px`);
        metaDivider.setAttribute('aria-valuenow', String(bounded));
        requestAnimationFrame(redrawEdges);
    };
    metaDivider.addEventListener('keydown', event => {
        if (event.key !== 'ArrowLeft' && event.key !== 'ArrowRight') return;
        event.preventDefault();
        const current = $('meta-code-pane').getBoundingClientRect().width;
        resizeCodePane(current + (event.key === 'ArrowLeft' ? 20 : -20));
    });
    metaDivider.addEventListener('pointerdown', event => {
        if (event.button !== 0)
            return;
        const dialog = $('meta-dialog');
        const shell = document.querySelector('#meta-dialog .meta-shell');
        if (!dialog || !shell)
            return;
        dividerDrag = { pointerId: event.pointerId, shell, dialog };
        metaDivider.setPointerCapture(event.pointerId);
        event.preventDefault();
    });
    metaDivider.addEventListener('pointermove', event => {
        if (!dividerDrag || dividerDrag.pointerId !== event.pointerId)
            return;
        const rect = dividerDrag.shell.getBoundingClientRect();
        resizeCodePane(rect.right - event.clientX);
    });
    const finishDividerDrag = event => {
        if (dividerDrag?.pointerId !== event.pointerId)
            return;
        dividerDrag = null;
        requestAnimationFrame(redrawEdges);
    };
    metaDivider.addEventListener('pointerup', finishDividerDrag);
    metaDivider.addEventListener('pointercancel', finishDividerDrag);
}
