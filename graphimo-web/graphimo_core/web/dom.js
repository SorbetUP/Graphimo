// Common DOM helpers for the trusted application only.
export const byId = id => document.getElementById(id);

export function element(tag, className = '', text) {
    const node = document.createElement(tag);
    if (className) node.className = className;
    if (text !== undefined) node.textContent = text;
    return node;
}

// One question, asked inside the app so no browser prompt() or confirm() ever
// interrupts the canvas or a MetaBlock dialog. Resolves to the trimmed text,
// `true` for a plain confirmation, or null when the person cancels.
let askResolve = null;
let askWired = false;
function wireAsk() {
    if (askWired)
        return;
    const dialog = byId('ask-dialog');
    if (!dialog)
        return;
    askWired = true;
    // Cancel is a plain button, never a submit one: Enter in the field must
    // confirm, not dismiss.
    byId('ask-cancel').onclick = () => dialog.close('cancel');
    dialog.querySelector('form').addEventListener('submit', e => {
        if (byId('ask-input').classList.contains('hidden') || byId('ask-input').value.trim())
            return;
        e.preventDefault();
        byId('ask-error').textContent = 'A name is required';
        byId('ask-input').focus();
    });
    dialog.addEventListener('close', () => {
        const resolve = askResolve;
        askResolve = null;
        if (!resolve)
            return;
        if (dialog.returnValue !== 'confirm')
            return resolve(null);
        resolve(byId('ask-input').classList.contains('hidden') ? true : byId('ask-input').value.trim());
    });
}

export function ask({ title, message = '', value = null, confirmLabel = 'Confirm', danger = false }) {
    wireAsk();
    const dialog = byId('ask-dialog'), input = byId('ask-input'), confirm = byId('ask-confirm');
    byId('ask-title').textContent = title;
    byId('ask-message').textContent = message;
    byId('ask-message').classList.toggle('hidden', !message);
    byId('ask-error').textContent = '';
    input.classList.toggle('hidden', value === null);
    input.value = value ?? '';
    confirm.textContent = confirmLabel;
    confirm.classList.toggle('danger', danger);
    confirm.classList.toggle('primary', !danger);
    dialog.returnValue = '';
    dialog.showModal();
    if (value === null)
        confirm.focus();
    else {
        input.focus();
        input.select();
    }
    return new Promise(resolve => {
        askResolve = resolve;
    });
}
