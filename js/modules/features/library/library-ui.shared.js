/**
 * Library UI Shared Helpers
 * Reused by library UI orchestration and template modules.
 */
window.EveLibrary = window.EveLibrary || {};
window.EveLibrary.UIShared = window.EveLibrary.UIShared || {};

(function (shared) {
    shared.normalizeLanguageFromCountryCode = function (value) {
        const raw = String(value || '').trim();
        if (!raw) return '';

        const upper = raw.toUpperCase();
        const languageByCode = {
            JA: 'Japanese',
            JP: 'Japanese',
            KO: 'Korean',
            KR: 'Korean',
            ZH: 'Chinese',
            CN: 'Chinese',
            TW: 'Chinese (Traditional)',
            HK: 'Chinese (Traditional)',
            EN: 'English',
            US: 'English',
            GB: 'English',
            AU: 'English',
            CA: 'English',
            ES: 'Spanish',
            MX: 'Spanish',
            AR: 'Spanish',
            CL: 'Spanish',
            CO: 'Spanish',
            PE: 'Spanish',
            PT: 'Portuguese',
            BR: 'Portuguese',
            FR: 'French',
            DE: 'German',
            IT: 'Italian',
            RU: 'Russian',
            TH: 'Thai',
            VI: 'Vietnamese',
            ID: 'Indonesian',
            TR: 'Turkish',
            PL: 'Polish',
            UA: 'Ukrainian'
        };

        if (languageByCode[upper]) return languageByCode[upper];
        if (/^[A-Z]{2,3}$/.test(upper)) return upper;
        return raw;
    };

    shared.parseUniqueCsvList = function (value) {
        const seen = new Set();
        return String(value || '')
            .split(',')
            .map(item => item.trim())
            .filter(Boolean)
            .filter(item => {
                const key = item.toLowerCase();
                if (seen.has(key)) return false;
                seen.add(key);
                return true;
            });
    };

    shared.normalizeListForInput = function (value) {
        if (Array.isArray(value)) {
            const seen = new Set();
            return value
                .map(item => String(item || '').trim())
                .filter(Boolean)
                .filter(item => {
                    const key = item.toLowerCase();
                    if (seen.has(key)) return false;
                    seen.add(key);
                    return true;
                })
                .join(', ');
        }
        return shared.parseUniqueCsvList(value).join(', ');
    };

    shared.formatTimestamp = function (value) {
        if (!value) return '-';
        const parsed = new Date(value);
        if (Number.isNaN(parsed.getTime())) return '-';
        return parsed.toLocaleString(undefined, {
            year: 'numeric',
            month: 'short',
            day: 'numeric',
            hour: 'numeric',
            minute: '2-digit'
        });
    };

    shared.formatOptionalScore = function (value) {
        if (value == null || (typeof value === 'string' && !value.trim())) return '';
        const n = Number(value);
        if (!Number.isFinite(n)) return '';
        return n.toFixed(2).replace(/\.?0+$/, '');
    };
})(window.EveLibrary.UIShared);
