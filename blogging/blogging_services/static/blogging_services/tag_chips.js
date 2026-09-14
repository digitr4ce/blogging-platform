document.addEventListener('alpine:init', () => {
  Alpine.data('tagChips', (initialValue = '') => ({
    raw: initialValue,

    slugify(text) {
      return text.toLowerCase().replace(/[^a-z0-9]+/g, '-').replace(/^-|-$/g, '').slice(0, 64);
    },

    get chips() {
      const seen = new Set();
      const out = [];
      for (const part of this.raw.split(',').map(value => value.trim()).filter(Boolean)) {
        const slug = this.slugify(part);
        if (!slug || seen.has(slug)) continue;
        seen.add(slug);
        out.push(slug);
      }
      return out;
    },

    remove(slug) {
      const parts = this.raw.split(',').map(value => value.trim()).filter(Boolean);
      const filtered = parts.filter(candidate => this.slugify(candidate) !== slug);
      this.raw = filtered.length ? filtered.join(', ') + ', ' : '';
    },

    addDelimiter() {
      const trimmed = this.raw.trim();
      if (trimmed && !trimmed.endsWith(',')) {
        this.raw = trimmed + ', ';
      }
    },
  }));
});
