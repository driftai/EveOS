// Strategy 2: CorsProxy.io (Raw HTML)
(function () {
    window.EveOS = window.EveOS || {};
    window.EveOS.Autotitle = window.EveOS.Autotitle || {};
    window.EveOS.Autotitle.Strategies = window.EveOS.Autotitle.Strategies || {};

    window.EveOS.Autotitle.Strategies.CorsProxy = async function (url, signal) {
        try {
            const res = await fetch(`https://corsproxy.io/?${encodeURIComponent(url)}`, { signal: signal });
            if (res.status === 403 || res.status === 429) {
                console.warn("CorsProxy blocked (403/429)");
                throw new Error("CorsProxy Blocked");
            }
            const text = await res.text();
            // Shared with AllOrigins, which the manifest loads first.
            const { cleanTitle, extractTitle, extractIcon, extractCover } = window.EveOS.Autotitle.HtmlParse;
            const t = cleanTitle(extractTitle(text));
            const i = extractIcon(text, url);
            const coverUrl = extractCover(text, url);
            if (t || i || coverUrl) return { title: t, icon: i, coverUrl };
        } catch (e) {
            console.warn("CorsProxy failed", e);
        }
        return null;
    };
})();
