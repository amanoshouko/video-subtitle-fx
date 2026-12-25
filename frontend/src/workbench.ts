// Use the same top layer as the editor dialogs, including nested confirmations.
function decision(message: string, initial?: string): Promise<string | null> {
    const dialog = document.createElement('dialog');
    dialog.className = 'gallery-dialog decision';
    dialog.setAttribute('aria-labelledby', 'decision-message');
    dialog.innerHTML = `<form method="dialog">
        <h2 id="decision-message"></h2>
        <input aria-labelledby="decision-message" autocomplete="off">
        <div class="dialog-footer">
            <button type="button" class="cancel">取消</button>
            <button type="submit" value="accept">确认</button>
        </div>
    </form>`;
    dialog.querySelector('h2')!.textContent = message;
    const field = dialog.querySelector('input')!;
    field.hidden = initial === undefined;
    field.value = initial ?? '';
    const cancel = dialog.querySelector<HTMLButtonElement>('.cancel')!;
    cancel.onclick = () => dialog.close();
    document.querySelector('sp-theme')!.append(dialog);
    return new Promise(resolve => {
        dialog.addEventListener('close', () => {
            dialog.remove();
            resolve(dialog.returnValue === 'accept' ? field.value : null);
        }, {once: true});
        dialog.showModal();
        if (field.hidden) cancel.focus();
        else field.select();
    });
}
export const ask = (message: string, initial = '') => decision(message, initial);
export const confirmAction = async (message: string) => (await decision(message)) !== null;

export function installHints() {
    const theme = document.querySelector('sp-theme')!;
    for (const control of theme.querySelectorAll<HTMLElement>('sp-action-button[title]')) {
        const tip = document.createElement('sp-tooltip');
        tip.setAttribute('self-managed', '');
        tip.setAttribute('placement', 'bottom');
        tip.setAttribute('slot', 'tooltip');
        tip.textContent = control.title;
        if (!control.hasAttribute('aria-label')) control.setAttribute('aria-label', control.title);
        control.removeAttribute('title');
        control.append(tip);
    }
}
