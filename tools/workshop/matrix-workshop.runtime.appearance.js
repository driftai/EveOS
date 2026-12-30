// Matrix appearance, character, toolbar, and canvas controls.
        function createGradient(context) {
            const gradient = context.createLinearGradient(0, 0, viewWidth, viewHeight);
            if (gradientMode && gradientColors) {
                gradientColors.forEach((color, index) => {
                    gradient.addColorStop(index / (gradientColors.length - 1), color);
                });
            } else {
                gradient.addColorStop(0, color);
                gradient.addColorStop(1, color);
            }
            return gradient;
        }

        function toggleGradient(checked) {
            gradientMode = checked;
            if (checked && !gradientColors) {
                const presetSelect = document.getElementById('gradientPresetSelect');
                updateGradientPreset(presetSelect.value);
            }
        }

        function updateGradientPreset(value) {
            const presets = {
                custom: [color, '#00ff88', color],
                cyber: ['#ff00ff', '#00ffff', '#ff4500'],
                neon: ['#ff073a', '#4dff03', '#03f7ff'],
                matrix2: ['#0f0', '#00ff88', '#00ff00']
            };
            gradientColors = presets[value];

            // If gradient mode is enabled, force a redraw
            if (gradientMode) {
                ctx.fillStyle = createGradient(ctx);
            }
        }

        function updateTheme(value) {
            const presets = new Map([
                ['matrix', '#00ff00'],
                ['cyberpunk', '#ff00ff'],
                ['neon', '#00ffff'],
                ['monochrome', '#ffffff']
            ]);
            if (presets.has(value)) updateColor(presets.get(value));
        }

        function updateGridColor(newColor) {
            gridColor = newColor;
            if (gridEnabled) {
                drawGrid();
            }
        }

        function updateGridOpacity(newOpacity) {
            gridOpacity = parseFloat(newOpacity);
            if (gridEnabled) {
                drawGrid();
            }
        }

        // Rain draws through helpers loaded by later Workshop scripts.
        if (document.readyState === 'loading') {
            document.addEventListener('DOMContentLoaded', startAnimation, { once: true });
        } else startAnimation();

        function togglePause() {
            paused = !paused;
        }

        function randomizeColor() {
            updateColor(`#${Math.floor(Math.random() * 0x1000000).toString(16).padStart(6, '0')}`);
        }

        function matrixHueHex(hue) {
            const sector = ((hue % 360 + 360) % 360) / 60;
            const x = Math.round(255 * (1 - Math.abs(sector % 2 - 1)));
            const rgb = [[255, x, 0], [x, 255, 0], [0, 255, x],
                [0, x, 255], [x, 0, 255], [255, 0, x]][Math.floor(sector)];
            return '#' + rgb.map(value => value.toString(16).padStart(2, '0')).join('');
        }

        function cycleMatrixColor() {
            // Preserve the saturated 100% / 50% hue cycle in picker-compatible RGB.
            updateColor(matrixHueHex(Math.random() * 360));
        }

        function syncWidgetColors() {
            // Phone widget frame + drag bar
            const pf = document.getElementById('bouncyPhoneFrame');
            if (pf) {
                pf.style.borderColor = color;
                pf.style.boxShadow = `0 0 20px ${color}`;
            }
            const dragBar = document.querySelector('.phone-drag-bar');
            if (dragBar) {
                dragBar.style.borderColor = color;
                dragBar.style.background = `rgba(${hexToRgbStr(color)}, 0.15)`;
            }
            document.querySelectorAll('.phone-drag-bar .grip').forEach(g => g.style.background = color);
            document.querySelectorAll('.phone-screen .phone-dot').forEach(d => {
                d.style.background = color;
                d.style.boxShadow = `0 0 5px ${color}`;
            });

            // Slideshow bar
            const slBar = document.getElementById('slideshowBar');
            if (slBar) slBar.style.borderTopColor = color;
            const slTab = document.querySelector('.slideshow-toggle-tab');
            if (slTab) slTab.style.borderColor = color;
            document.querySelectorAll('.sl-btn').forEach(btn => {
                btn.style.borderColor = color;
                btn.style.color = color;
            });
            document.querySelectorAll('.sl-thumb').forEach(t => t.style.borderColor = color);
            document.querySelectorAll('.sl-status').forEach(s => s.style.color = color);
            document.querySelectorAll('.sl-opacity-ctrl label').forEach(l => l.style.color = color);
            window.EveMatrixDatapackPhone?.syncColor?.(color);
        }

        function normalizeMatrixColor(value) {
            if (typeof value !== 'string') return null;
            // Older Matrix settings could export the original saturated hue cycle as HSL.
            const legacy = /^hsl\(([-+]?(?:\d+(?:\.\d*)?|\.\d+)(?:e[-+]?\d+)?),\s*100%,\s*50%\)$/i.exec(value);
            if (legacy && Number.isFinite(Number(legacy[1]))) return matrixHueHex(Number(legacy[1]));
            if (!/^#(?:[0-9a-f]{3}|[0-9a-f]{6})$/i.test(value)) return null;
            const hex = value.slice(1).toLowerCase();
            return '#' + (hex.length === 3 ? [...hex].map(c => c + c).join('') : hex);
        }

        // Helper: hex color to "r, g, b" string
        function hexToRgbStr(hex) {
            const normalized = normalizeMatrixColor(hex);
            if (!normalized) return '0, 255, 0'; // fallback for HSL animation
            const n = parseInt(normalized.slice(1), 16);
            return `${(n >> 16) & 255}, ${(n >> 8) & 255}, ${n & 255}`;
        }

        function updateColor(newColor) {
            const normalized = normalizeMatrixColor(newColor);
            if (!normalized) return false;
            color = normalized;
            document.getElementById('colorPicker').value = color;
            updateMenuButtonColor(color);
            syncWidgetColors();
            if (gradientMode && document.getElementById('gradientPresetSelect').value === 'custom') {
                updateGradientPreset('custom');
            }
            return true;
        }

        function updateMenuButtonColor(newColor) {
            document.getElementById('toggleToolbar').style.backgroundColor = newColor;
            document.getElementById('toggleToolbar').style.color = getContrastColor(newColor);
        }

        function getContrastColor(hexcolor) {
            const normalized = normalizeMatrixColor(hexcolor);
            if (!normalized) return 'white';
            const [r, g, b] = hexToRgbStr(normalized).split(', ').map(Number);
            const yiq = ((r * 299) + (g * 587) + (b * 114)) / 1000;
            return (yiq >= 128) ? 'black' : 'white';
        }

        function updateSpeed(newSpeed) {
            speed = parseInt(newSpeed);
            startAnimation();
        }

        function updateFontSize(newSize) {
            fontSize = parseInt(newSize);
            columns = viewWidth / fontSize;
            rainDrops = Array(Math.ceil(columns)).fill(1);
            rainOpeningWave = true;
            rainDropsChars = Array(Math.ceil(columns)).fill().map(() => alphabet.charAt(Math.floor(Math.random() * alphabet.length)));
        }

        function updateFadeSpeed(newSpeed) {
            fadeSpeed = parseFloat(newSpeed);
        }

        function updateCharacterSet(set, restoredSelection) {
            const customControls = document.getElementById('customCharSetControls');

            switch (set) {
                case 'binary':
                    alphabet = '01';
                    customControls.style.display = 'none';
                    break;
                case 'ascii':
                    alphabet = '';
                    for (let i = 33; i <= 126; i++) {
                        alphabet += String.fromCharCode(i);
                    }
                    customControls.style.display = 'none';
                    break;
                case 'custom':
                    customControls.style.display = 'block';
                    const customInput = document.getElementById('customCharInput');
                    if (customInput.value) {
                        alphabet = customInput.value;
                    } else {
                        customInput.value = alphabet;
                    }
                    break;
                default: // matrix
                    alphabet = katakana + latin + nums;
                    customControls.style.display = 'none';
            }

            // Normal changes select the new alphabet; settings restore only valid saved characters.
            const available = new Set(alphabet.split(''));
            const retained = Array.isArray(restoredSelection)
                ? new Set(restoredSelection.filter(char => available.has(char))) : null;
            selectedChars = retained?.size ? retained : available;
            updateCharacterSelector();
            updateCharacterChangeIntervalState();

            // Refresh all characters
            rainDropsChars = rainDropsChars.map(() =>
                getRandomSelectedChar()
            );
        }

        function updateCustomCharSet(value) {
            if (value.length > 0) {
                alphabet = value;
                // Reset character selection
                selectedChars = new Set(alphabet.split(''));
                updateCharacterSelector();
                updateCharacterChangeIntervalState();

                // Refresh all characters
                rainDropsChars = rainDropsChars.map(() =>
                    getRandomSelectedChar()
                );
            }
        }

        function toggleCharacterSelector(event) {
            if (event) {
                event.preventDefault();
                event.stopPropagation();
            }
            const selector = document.getElementById('characterSelector');
            const btn = document.getElementById('charSelectorBtn');

            if (!selector.classList.contains('visible')) {
                // Close any other open selectors first
                document.querySelectorAll('.character-selector.visible').forEach(sel => {
                    if (sel !== selector) {
                        sel.classList.remove('visible');
                    }
                });

                selector.classList.add('visible');
                btn.classList.add('active');

                // Position the selector
                const btnRect = btn.getBoundingClientRect();
                const selectorHeight = selector.offsetHeight;
                const windowHeight = window.innerHeight;

                // Check if there's room below the button
                if (btnRect.bottom + selectorHeight > windowHeight) {
                    // Position above the button if not enough space below
                    selector.style.top = 'auto';
                    selector.style.bottom = '100%';
                    selector.style.marginTop = '0';
                    selector.style.marginBottom = '5px';
                } else {
                    // Position below the button
                    selector.style.top = '100%';
                    selector.style.bottom = 'auto';
                    selector.style.marginTop = '5px';
                    selector.style.marginBottom = '0';
                }

                // Add click outside listener
                setTimeout(() => {
                    document.addEventListener('click', closeCharacterSelector);
                }, 0);
            } else {
                closeCharacterSelector();
            }
        }

        function closeCharacterSelector(event) {
            const selector = document.getElementById('characterSelector');
            const btn = document.getElementById('charSelectorBtn');
            const container = document.querySelector('.character-selector-container');

            if (event) {
                const isClickInside = container.contains(event.target);
                if (isClickInside && event.target !== btn) return;
            }

            selector.classList.remove('visible');
            btn.classList.remove('active');
            document.removeEventListener('click', closeCharacterSelector);
        }

        function updateCharacterSelector() {
            const grid = document.getElementById('characterGrid');
            grid.innerHTML = '';

            alphabet.split('').forEach(char => {
                const box = document.createElement('div');
                box.className = `char-box ${selectedChars.has(char) ? 'selected' : ''}`;
                box.textContent = char;
                box.onclick = (e) => {
                    e.preventDefault();
                    e.stopPropagation();
                    if (selectedChars.has(char)) {
                        if (selectedChars.size > 1) {
                            selectedChars.delete(char);
                        }
                    } else {
                        selectedChars.add(char);
                    }
                    updateCharacterSelector();
                    updateCharacterChangeIntervalState();
                };
                grid.appendChild(box);
            });
        }

        function selectAllCharacters() {
            selectedChars = new Set(alphabet.split(''));
            updateCharacterSelector();
            updateCharacterChangeIntervalState();
        }

        function deselectAllCharacters() {
            const firstChar = alphabet[0];
            selectedChars = new Set([firstChar]);
            updateCharacterSelector();
            updateCharacterChangeIntervalState();
        }

        function updateCharacterChangeIntervalState() {
            const lineChangeControls = document.getElementById('characterChangeIntervalControls');
            const isSingleChar = selectedChars.size === 1;

            if (isSingleChar) {
                lineChangeControls.setAttribute('aria-disabled', 'true');
                lineChangeControls.style.opacity = '0.5';
                lineChangeControls.style.pointerEvents = 'none';
                document.getElementById('lineChangeSlider').disabled = true;
                document.getElementById('minLineChange').disabled = true;
                document.getElementById('maxLineChange').disabled = true;
            } else {
                lineChangeControls.setAttribute('aria-disabled', 'false');
                lineChangeControls.style.opacity = '1';
                lineChangeControls.style.pointerEvents = 'auto';
                document.getElementById('lineChangeSlider').disabled = false;
                document.getElementById('minLineChange').disabled = false;
                document.getElementById('maxLineChange').disabled = false;
            }
        }

        function getRandomSelectedChar() {
            const chars = Array.from(selectedChars);
            return chars[Math.floor(Math.random() * chars.length)];
        }

        function toggleFullscreen() {
            return window.EveMatrixWindowMode?.toggleImmersiveFullscreen?.();
        }

        function toggleToolbar() {
            document.getElementById('toolbar').classList.toggle('hidden');
        }

        function normalizeLineChange(value, fallback) {
            const parsed = Number.parseInt(value, 10);
            return Number.isSafeInteger(parsed) ? Math.max(1, parsed) : fallback;
        }

        function updateLineChangeRange() {
            const minInput = document.getElementById('minLineChange');
            const maxInput = document.getElementById('maxLineChange');
            const slider = document.getElementById('lineChangeSlider');
            const current = slider.value;

            // Keep the input fields, active bounds and actual rain interval in agreement.
            minLineChange = normalizeLineChange(minInput.value, normalizeLineChange(minLineChange, 1));
            maxLineChange = Math.max(minLineChange,
                normalizeLineChange(maxInput.value, normalizeLineChange(maxLineChange, minLineChange)));
            minInput.value = minLineChange;
            maxInput.value = maxLineChange;
            slider.min = minLineChange;
            slider.max = maxLineChange;

            const range = maxLineChange - minLineChange;
            const baseWidth = 150; // Base width in pixels
            const width = Math.max(baseWidth, range * 30);
            slider.style.width = `${width}px`;
            updateLineChangeRate(current);
        }

        function updateLineChangeRate(newRate) {
            const rate = normalizeLineChange(newRate, normalizeLineChange(lineChangeRate, minLineChange));
            lineChangeRate = Math.min(maxLineChange, Math.max(minLineChange, rate));
            document.getElementById('lineChangeSlider').value = lineChangeRate;
        }
