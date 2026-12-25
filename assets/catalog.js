// Both the canvas and addon pickers retain their own placement semantics.
export function searchComponents(entries, query) {
    const terms = query.toLowerCase().trim().split(/\s+/).filter(Boolean);
    if (!terms.length) return entries;
    const exact = [], prefix = [], other = [];
    for (const entry of entries) {
        const name = entry.name.toLowerCase();
        const text = [name, entry.category, entry.signature, entry.description, entry.scope].join(' ').toLowerCase();
        if (!terms.every(term => text.includes(term))) continue;
        if (name === terms.join(' ')) exact.push(entry);
        else if (name.startsWith(terms[0])) prefix.push(entry);
        else other.push(entry);
    }
    return [...exact, ...prefix, ...other];
}
