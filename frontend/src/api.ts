/** Local transport. All requests stay on the loopback workbench. */
export async function api<T = any>(path: string, data: any): Promise<T> {
    const response = await fetch(path, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(data) });
    const value = await response.json();
    if (!response.ok)
        throw Error(value.error || response.statusText);
    return value;
}
