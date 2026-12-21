// Live models have no use for the bundled Qwen SVG layouts and annotated source.
const live = new URLSearchParams(location.search).get('live') === '1';
const scripts = live ? [] : ['data/model.js', 'data/scopes.js', 'data/code.js'];
if (live) {
    window.QWEN_SCOPES = {};
    window.BYHAND_CODE = {heads:{diagram:''}, backends:{'pytorch-plain':{
        title:'PyTorch', map:{},
        html:'<div class="bh-code"><div class="code"><pre></pre></div></div>'
    }}};
}
const snapshot = new URLSearchParams(location.search).has('snapshot');
for (const src of snapshot ? ['layout.js', 'live.js', 'snapshot.js'] : [...scripts, 'layout.js', 'live.js', 'export.js', 'app.js', 'layers.js', 'editor.js']) {
    const script = document.createElement('script');
    script.async = false;
    script.src = src;
    document.head.append(script);
}
