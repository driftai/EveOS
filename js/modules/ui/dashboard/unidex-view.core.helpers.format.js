window.UnidexViewModules = window.UnidexViewModules || {};

(function () {
    window.UnidexViewModules.createCoreHelperFormat = function createCoreHelperFormat() {
        function escapeHtml(value) {
            return String(value ?? '')
                .replace(/&/g, '&amp;')
                .replace(/</g, '&lt;')
                .replace(/>/g, '&gt;')
                .replace(/"/g, '&quot;')
                .replace(/'/g, '&#39;');
        }

        function encodeParam(value) {
            return encodeURIComponent(String(value ?? ''));
        }

        function decodeParam(value) {
            const text = String(value || '').trim();
            if (!text) return '';
            try {
                return decodeURIComponent(text);
            } catch (error) {
                return text;
            }
        }

        function getDomain(rawUrl) {
            try {
                return new URL(rawUrl).hostname || String(rawUrl || '');
            } catch (error) {
                return String(rawUrl || '');
            }
        }

        function truncateText(value, maxLength) {
            const text = String(value || '').trim();
            if (!text) return '';
            if (text.length <= maxLength) return text;
            return `${text.slice(0, Math.max(0, maxLength - 1)).trimEnd()}...`;
        }

        function getMediaTypeLabel(entry) {
            const rawType = Array.isArray(entry?.mediaTypes) && entry.mediaTypes.length
                ? String(entry.mediaTypes[0] || '').trim()
                : '';
            if (!rawType) return '';
            if (rawType === 'graphicNovels') return 'Graphic Novel';
            if (rawType === 'novels') return 'Novel';
            if (rawType === 'films') return 'Film/Series';
            return rawType;
        }

        function getProgressLabel(entry) {
            if (!entry || typeof entry !== 'object') return '';
            const season = Number(entry.season || 0);
            const episode = Number(entry.episode || 0);
            if (season > 0 || episode > 0) return `S${Math.max(0, season)} E${Math.max(0, episode)}`;

            const graphicChapter = Number(entry.graphicChapter || 0);
            if (graphicChapter > 0) return `Chapter ${graphicChapter}`;

            const novelChapter = Number(entry.novelChapter || 0);
            if (novelChapter > 0) return `Chapter ${novelChapter}`;

            const chapter = Number(entry.chapter || 0);
            if (chapter > 0) return `Chapter ${chapter}`;
            return '';
        }

        function buildBookmarkIconHtml(link, safeTitle) {
            return window.EveFaviconUtils.buildBookmarkIconHtml(link, safeTitle, escapeHtml, getDomain, '&#128279;');
        }

        return {
            escapeHtml,
            encodeParam,
            decodeParam,
            getDomain,
            truncateText,
            getMediaTypeLabel,
            getProgressLabel,
            buildBookmarkIconHtml
        };
    };
})();
