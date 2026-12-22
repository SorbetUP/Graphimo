(() => {
  'use strict';

  const NS = 'http://www.w3.org/2000/svg';
  const FONT_FILES = [
    ['IBM Plex Sans', 400, 'assets/ibm-plex-sans-latin-400-normal-CDDApCn2.woff2'],
    ['IBM Plex Sans', 500, 'assets/ibm-plex-sans-latin-500-normal-6ng42L7E.woff2'],
    ['IBM Plex Sans', 600, 'assets/ibm-plex-sans-latin-600-normal-CuJfVYMP.woff2'],
    ['IBM Plex Mono', 400, 'assets/ibm-plex-mono-latin-400-normal-DMJ8VG8y.woff2'],
    ['IBM Plex Mono', 500, 'assets/ibm-plex-mono-latin-500-normal-DSY6xOcd.woff2'],
  ];
  const STYLE_PROPERTIES = [
    'color', 'display', 'visibility', 'opacity', 'fill', 'fill-opacity',
    'stroke', 'stroke-width', 'stroke-opacity', 'stroke-dasharray',
    'stroke-linecap', 'stroke-linejoin', 'font-family', 'font-size',
    'font-weight', 'font-style', 'text-anchor', 'letter-spacing', 'paint-order',
  ];
  let fontsPromise;

  function base64(buffer) {
    const bytes = new Uint8Array(buffer);
    let binary = '';
    for (let i = 0; i < bytes.length; i += 0x8000)
      binary += String.fromCharCode(...bytes.subarray(i, i + 0x8000));
    return btoa(binary);
  }

  async function fontFace(family, weight, path) {
    try {
      const response = await fetch(new URL(path, location.href));
      if (!response.ok) return '';
      const data = base64(await response.arrayBuffer());
      return `@font-face{font-family:'${family}';font-style:normal;font-weight:${weight};src:url(data:font/woff2;base64,${data}) format('woff2');}`;
    } catch {
      return '';
    }
  }

  function fontCss() {
    if (!fontsPromise)
      fontsPromise = Promise.all(FONT_FILES.map(font => fontFace(...font))).then(faces => faces.join('\n'));
    return fontsPromise;
  }

  function inlineStyles(source, clone) {
    const originals = [source, ...source.querySelectorAll('*')];
    const copies = [clone, ...clone.querySelectorAll('*')];
    originals.forEach((node, index) => {
      const computed = getComputedStyle(node);
      for (const property of STYLE_PROPERTIES) {
        let value = computed.getPropertyValue(property);
        if (!value) continue;
        if (property === 'font-family' && value.includes('system-ui'))
          value = "'IBM Plex Sans', sans-serif";
        copies[index].style.setProperty(property, value);
      }
    });
  }

  async function standalone(svg, options) {
    await document.fonts.ready;
    const css = await fontCss();
    const classes = [[svg, svg.getAttribute('class')],
      ...[...svg.querySelectorAll('[class]')].map(node => [node, node.getAttribute('class')])];
    let clone;
    try {
      // Export the architecture, not the current hover or selection state.
      for (const [node] of classes)
        node.classList.remove('lit', 'hot', 'connected', 'traced', 'endpoint', 'inspecting', 'has-selection', 'moving');
      clone = svg.cloneNode(true);
      inlineStyles(svg, clone);
    } finally {
      for (const [node, value] of classes) {
        if (value == null) node.removeAttribute('class');
        else node.setAttribute('class', value);
      }
    }

    clone.querySelectorAll('.insert-layer, .hit, .fold-indicator, .trace-route').forEach(node => node.remove());
    clone.querySelectorAll('[tabindex]').forEach(node => node.removeAttribute('tabindex'));
    clone.classList.remove('has-selection', 'moving');
    clone.style.removeProperty('width');
    clone.style.removeProperty('height');
    clone.setAttribute('xmlns', NS);
    clone.setAttribute('width', String(options.width));
    clone.setAttribute('height', String(options.height));
    clone.setAttribute('viewBox', options.viewBox);

    const style = document.createElementNS(NS, 'style');
    style.textContent = css;
    clone.insertBefore(style, clone.firstChild);
    const [x, y, width, height] = options.viewBox.trim().split(/[\s,]+/).map(Number);
    const background = document.createElementNS(NS, 'rect');
    background.setAttribute('x', String(x));
    background.setAttribute('y', String(y));
    background.setAttribute('width', String(width));
    background.setAttribute('height', String(height));
    background.setAttribute('fill', options.background);
    clone.insertBefore(background, style.nextSibling);
    return '<?xml version="1.0" encoding="UTF-8"?>\n' + new XMLSerializer().serializeToString(clone);
  }

  function download(blob, filename) {
    const url = URL.createObjectURL(blob);
    const link = document.createElement('a');
    link.href = url;
    link.download = filename;
    link.click();
    setTimeout(() => URL.revokeObjectURL(url), 2000);
  }

  function rasterize(text, options) {
    return new Promise((resolve, reject) => {
      const url = URL.createObjectURL(new Blob([text], {type: 'image/svg+xml;charset=utf-8'}));
      const image = new Image();
      image.onload = () => {
        try {
          const scale = Math.min(3, 8192 / options.width, 8192 / options.height);
          if (scale < .25) throw Error('Diagram is too large for PNG; use SVG instead.');
          const canvas = document.createElement('canvas');
          canvas.width = Math.max(1, Math.round(options.width * scale));
          canvas.height = Math.max(1, Math.round(options.height * scale));
          const context = canvas.getContext('2d');
          context.fillStyle = options.background;
          context.fillRect(0, 0, canvas.width, canvas.height);
          context.drawImage(image, 0, 0, canvas.width, canvas.height);
          canvas.toBlob(blob => {
            URL.revokeObjectURL(url);
            if (blob) resolve(blob);
            else reject(Error('PNG export failed.'));
          }, 'image/png');
        } catch (error) {
          URL.revokeObjectURL(url);
          reject(error);
        }
      };
      image.onerror = () => {
        URL.revokeObjectURL(url);
        reject(Error('The diagram could not be rasterized.'));
      };
      image.src = url;
    });
  }

  window.exportDiagram = async (svg, options) => {
    const text = await standalone(svg, options);
    if (options.format === 'svg') {
      download(new Blob([text], {type: 'image/svg+xml;charset=utf-8'}), options.filename + '.svg');
      return;
    }
    if (options.format !== 'png') throw Error('Unknown export format: ' + options.format);
    download(await rasterize(text, options), options.filename + '.png');
  };
})();
