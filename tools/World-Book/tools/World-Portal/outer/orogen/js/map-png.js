// Shared PNG delivery for single and batch map exports.
export function downloadPng(blob, filename) {
    const url = URL.createObjectURL(blob);
    try {
        const link = document.createElement('a');
        link.href = url;
        link.download = filename;
        link.click();
    } finally {
        setTimeout(() => URL.revokeObjectURL(url), 5000);
    }
}

export async function downloadCanvasPng(canvas, filename, { reuseCanvas = false } = {}) {
    let saved = false;
    try {
        const blob = await new Promise(resolve => canvas.toBlob(resolve, 'image/png'));
        if (!blob) throw new Error('The canvas encoder did not produce a PNG.');
        downloadPng(blob, filename);
        saved = true;
    } finally {
        // Batch exports can reuse the canvas only after a successful encode.
        if (!reuseCanvas || !saved) canvas.width = canvas.height = 0;
    }
}
