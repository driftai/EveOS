(function () {
    'use strict';

    const FAVICON_PROVIDER_BASE = 'https://icons.duckduckgo.com/ip3';
    const FAILURE_STORAGE_KEY = 'eveFaviconFailureCacheV2';
    const FAILURE_TTL_MS = 14 * 24 * 60 * 60 * 1000;
    const placeholderCache = new Map();
    const failureCache = new Map();
    let failureCacheLoaded = false;

    function normalizeDomain(domain) {
        return String(domain || '').toLowerCase().replace(/^www\./, '');
    }

    function isReservedTestDomain(domain) {
        const normalized = normalizeDomain(domain);
        return normalized === 'example'
            || normalized.endsWith('.example')
            || normalized === 'test'
            || normalized.endsWith('.test')
            || normalized === 'invalid'
            || normalized.endsWith('.invalid');
    }

    function getDomainFromUrl(rawUrl) {
        const text = String(rawUrl || '').trim();
        if (!text) return '';

        try {
            return normalizeDomain(new URL(text).hostname || '');
        } catch (error) {
            // Fall through to scheme-less / malformed URL recovery.
        }

        try {
            if (!/^[a-z][a-z0-9+.-]*:/i.test(text)) {
                return normalizeDomain(new URL(`https://${text}`).hostname || '');
            }
        } catch (error) {
            // Fall through to plain-text extraction.
        }

        const candidate = text
            .replace(/^[a-z][a-z0-9+.-]*:\/\//i, '')
            .split(/[/?#]/)[0]
            .split('@')
            .pop()
            .replace(/:\d+$/, '');

        return normalizeDomain(candidate);
    }

    function isLocalContext() {
        try {
            return window.location && window.location.protocol === 'file:';
        } catch (e) {
            return false;
        }
    }

    function buildRemoteUrl(domain, size) {
        const normalized = normalizeDomain(domain);
        if (!normalized || isReservedTestDomain(normalized)) return '';
        return `${FAVICON_PROVIDER_BASE}/${encodeURIComponent(normalized)}.ico`;
    }

    function loadFailureCache() {
        if (failureCacheLoaded) return;
        failureCacheLoaded = true;

        try {
            const raw = window.localStorage?.getItem(FAILURE_STORAGE_KEY);
            if (!raw) return;
            const parsed = JSON.parse(raw);
            if (!parsed || typeof parsed !== 'object') return;

            const now = Date.now();
            Object.entries(parsed).forEach(function ([domain, ts]) {
                const normalized = normalizeDomain(domain);
                const stamp = Number(ts || 0);
                if (!normalized || !Number.isFinite(stamp)) return;
                if (now - stamp > FAILURE_TTL_MS) return;
                failureCache.set(normalized, stamp);
            });
        } catch (error) {
            failureCache.clear();
        }
    }

    function persistFailureCache() {
        try {
            const payload = {};
            const now = Date.now();
            for (const [domain, ts] of failureCache.entries()) {
                if (now - Number(ts || 0) > FAILURE_TTL_MS) continue;
                payload[domain] = Number(ts || now);
            }
            window.localStorage?.setItem(FAILURE_STORAGE_KEY, JSON.stringify(payload));
        } catch (error) {
            // Ignore persistence failures.
        }
    }

    function pruneFailureCache() {
        loadFailureCache();
        const now = Date.now();
        let dirty = false;
        for (const [domain, ts] of failureCache.entries()) {
            if (now - Number(ts || 0) <= FAILURE_TTL_MS) continue;
            failureCache.delete(domain);
            dirty = true;
        }
        if (dirty) persistFailureCache();
    }

    function markDomainFailure(domain) {
        const normalized = normalizeDomain(domain);
        if (!normalized) return;
        loadFailureCache();
        failureCache.set(normalized, Date.now());
        persistFailureCache();
    }

    function clearDomainFailure(domain) {
        const normalized = normalizeDomain(domain);
        if (!normalized) return;
        loadFailureCache();
        if (!failureCache.delete(normalized)) return;
        persistFailureCache();
    }

    function hasDomainFailure(domain) {
        const normalized = normalizeDomain(domain);
        if (!normalized) return false;
        pruneFailureCache();
        return failureCache.has(normalized);
    }

    function isRemoteFaviconUrl(value) {
        const text = String(value || '').toLowerCase();
        return text.includes('google.com/s2/favicons')
            || text.includes('gstatic.com/faviconv2')
            || text.includes('icons.duckduckgo.com/ip3/');
    }

    function isLocalRenderableIcon(value) {
        const text = String(value || '').trim();
        if (!text) return false;
        return !isRemoteFaviconUrl(text);
    }

    function hashString(value) {
        let hash = 0;
        const text = String(value || '');
        for (let i = 0; i < text.length; i++) {
            hash = ((hash << 5) - hash) + text.charCodeAt(i);
            hash |= 0;
        }
        return Math.abs(hash);
    }

    function buildPlaceholderSrc(domain, size) {
        const normalized = normalizeDomain(domain) || 'bookmark';
        const key = `${normalized}|${size || 32}`;
        if (placeholderCache.has(key)) return placeholderCache.get(key);

        const sz = size || 32;
        const palettes = [
            { bg: '#1f3b73', fg: '#f5f7ff' },
            { bg: '#0f766e', fg: '#ecfeff' },
            { bg: '#7c2d12', fg: '#fff7ed' },
            { bg: '#6d28d9', fg: '#f5f3ff' },
            { bg: '#9f1239', fg: '#fff1f2' },
            { bg: '#365314', fg: '#f7fee7' },
            { bg: '#1d4ed8', fg: '#eff6ff' },
            { bg: '#7f1d1d', fg: '#fef2f2' }
        ];
        const palette = palettes[hashString(normalized) % palettes.length];
        const labelMatch = normalized.match(/[a-z0-9]/i);
        const label = (labelMatch ? labelMatch[0] : '?').toUpperCase();
        const radius = Math.max(6, Math.round(sz * 0.22));
        const fontSize = Math.max(12, Math.round(sz * 0.5));
        const svg = [
            `<svg xmlns="http://www.w3.org/2000/svg" width="${sz}" height="${sz}" viewBox="0 0 ${sz} ${sz}">`,
            `<rect width="${sz}" height="${sz}" rx="${radius}" fill="${palette.bg}"/>`,
            `<text x="50%" y="52%" text-anchor="middle" dominant-baseline="middle" font-family="Segoe UI, Arial, sans-serif" font-size="${fontSize}" font-weight="700" fill="${palette.fg}">${label}</text>`,
            '</svg>'
        ].join('');
        const dataUri = `data:image/svg+xml;charset=UTF-8,${encodeURIComponent(svg)}`;
        placeholderCache.set(key, dataUri);
        return dataUri;
    }

    function getFallbackSrc(domain, size) {
        const normalized = normalizeDomain(domain) || 'bookmark';
        return buildPlaceholderSrc(normalized, size || 32);
    }

    function getSrc(domain, size) {
        const normalized = normalizeDomain(domain);
        if (!normalized) return '';
        if (isReservedTestDomain(normalized)) return getFallbackSrc(normalized, size || 32);

        if (window.EveFaviconCache && typeof window.EveFaviconCache.getSrc === 'function') {
            const cachedSrc = window.EveFaviconCache.getSrc(normalized, size || 32);
            if (isLocalRenderableIcon(cachedSrc)) {
                clearDomainFailure(normalized);
                return cachedSrc;
            }
        }

        return getFallbackSrc(normalized, size || 32);
    }

    function getBestEffortSrc(domain, size) {
        const normalized = normalizeDomain(domain);
        if (!normalized) return '';

        const src = getSrc(normalized, size);
        if (src) return src;

        return getFallbackSrc(normalized, size || 32);
    }

    function createFallbackNode(image) {
        const fallback = document.createElement('span');
        fallback.textContent = String.fromCodePoint(0x1F310);
        fallback.style.fontSize = '1.1rem';
        fallback.style.lineHeight = '1';
        fallback.className = image?.dataset?.fallbackClass || 'eve-favicon-fallback';
        return fallback;
    }

    function handleImageError(image) {
        if (!image) return false;
        image.style.display = '';

        const domain = normalizeDomain(
            image.dataset?.faviconDomain
            || image.dataset?.domain
            || getDomainFromUrl(image.currentSrc || image.src || '')
        );
        const size = Number(image.dataset?.faviconSize || image.width || image.height || 32) || 32;
        const fallbackSrc = String(image.dataset?.fallbackSrc || '').trim() || getFallbackSrc(domain, size);
        const currentSrc = String(image.currentSrc || image.src || '');

        if (domain && isRemoteFaviconUrl(currentSrc)) {
            markDomainFailure(domain);
        }

        if (fallbackSrc) {
            if (image.dataset.fallbackApplied === '1') {
                image.onerror = null;
                image.style.display = '';
                if (image.src !== fallbackSrc) image.src = fallbackSrc;
                return true;
            }
            image.dataset.fallbackApplied = '1';
            image.onerror = function () {
                image.onerror = null;
                image.style.display = '';
                if (image.src !== fallbackSrc) image.src = fallbackSrc;
            };
            image.src = fallbackSrc;
            return true;
        }

        const fallbackNode = createFallbackNode(image);
        image.replaceWith(fallbackNode);
        return false;
    }

    function isReservedBookmarkIconUrl(value) {
        const text = String(value || '').trim();
        if (!text) return false;
        const faviconUtils = window.EveFaviconUtils || null;
        if (faviconUtils && typeof faviconUtils.isReservedIconUrl === 'function') {
            return !!faviconUtils.isReservedIconUrl(text);
        }
        try {
            const host = new URL(text).hostname.toLowerCase();
            return host === 'example'
                || host.endsWith('.example')
                || host === 'test'
                || host.endsWith('.test')
                || host === 'invalid'
                || host.endsWith('.invalid');
        } catch (error) {
            return false;
        }
    }

    function buildBookmarkIconHtml(link, safeTitle, escapeHtml, getDomain, noDomainIcon) {
        const faviconUtils = window.EveFaviconUtils || null;
        const iconRaw = String(link?.icon || '').trim();
        const iconNormalized = iconRaw.replace(/\uFE0F/g, '');
        const isLegacyLinkIcon = iconNormalized === '\u{1F517}';
        const customIconIsImage = /^(?:https?:\/\/|data:)/i.test(iconRaw) || iconRaw.startsWith('/');
        const hasCustomIcon = !!iconNormalized && !isLegacyLinkIcon && !(customIconIsImage && isReservedBookmarkIconUrl(iconRaw));
        const fallbackDomain = faviconUtils && typeof faviconUtils.getDomainFromUrl === 'function'
            ? faviconUtils.getDomainFromUrl(link?.url)
            : getDomain(link?.url);
        const fallbackSrc = faviconUtils && typeof faviconUtils.getFallbackSrc === 'function'
            ? faviconUtils.getFallbackSrc(fallbackDomain, 64)
            : '';
        const safeFallbackSrc = escapeHtml(fallbackSrc);
        const fallbackAttr = safeFallbackSrc ? ` data-fallback-src="${safeFallbackSrc}"` : '';
        const faviconDomainAttr = fallbackDomain ? ` data-favicon-domain="${escapeHtml(fallbackDomain)}"` : '';
        const faviconSizeAttr = ' data-favicon-size="64"';
        const fallbackOnError = `if(window.EveFaviconUtils&&typeof window.EveFaviconUtils.handleImageError==='function'){window.EveFaviconUtils.handleImageError(this);return;}this.onerror=null;this.replaceWith(document.createTextNode(String.fromCodePoint(0x1F310)));`;

        if (hasCustomIcon) {
            if (customIconIsImage) {
                const safeIconUrl = escapeHtml(iconRaw);
                return `<img class="unidex-entry-bookmark-icon-img" src="${safeIconUrl}" alt="${safeTitle} icon"${fallbackAttr}${faviconDomainAttr}${faviconSizeAttr} loading="lazy" referrerpolicy="no-referrer" onerror="${fallbackOnError}">`;
            }
            return `<span class="unidex-entry-bookmark-icon-emoji">${escapeHtml(iconRaw)}</span>`;
        }

        const sourceUrl = String(link?.url || '').trim();
        const isLocal = sourceUrl.startsWith('file://');
        const domain = fallbackDomain;
        const hasDomain = !isLocal && !!domain;
        if (hasDomain) {
            const cachedSrc = faviconUtils && typeof faviconUtils.getBestEffortSrc === 'function'
                ? faviconUtils.getBestEffortSrc(domain, 64)
                : '';
            return `<img class="unidex-entry-bookmark-icon-img" src="${escapeHtml(cachedSrc)}" alt="${safeTitle} icon"${fallbackAttr}${faviconDomainAttr}${faviconSizeAttr} loading="lazy" referrerpolicy="no-referrer" onerror="${fallbackOnError}">`;
        }

        return `<span class="unidex-entry-bookmark-icon-fallback">${noDomainIcon}</span>`;
    }

    window.EveFaviconUtils = {
        normalizeDomain,
        getDomainFromUrl,
        getSrc,
        getBestEffortSrc,
        getFallbackSrc,
        buildPlaceholderSrc,
        buildRemoteUrl,
        isLocalContext,
        isReservedTestDomain,
        hasDomainFailure,
        markDomainFailure,
        clearDomainFailure,
        handleImageError,
        buildBookmarkIconHtml
    };
})();
