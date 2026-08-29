/**
 * Aadhirta Multilingual Voice Agent - Integrated Port 5001 Service
 * Handles communication with the Gemini 5-Key Fallback backend on Port 5001 (/api/n8n/webhook),
 * raw 16-bit PCM (24000Hz) audio conversion to standard WAV, and playback.
 */

(function(window) {
    // Primary Webhook Endpoint (Native Port 5001 with 0% CORS issues)
    const N8N_PRIMARY_URL = '/api/n8n/webhook';

    /**
     * Map client language codes to friendly names
     */
    function mapLanguage(langCode) {
        if (!langCode || langCode === 'auto') return 'auto';
        const l = String(langCode).toLowerCase();
        if (l === 'te' || l.includes('telugu')) return 'Telugu';
        if (l === 'hi' || l.includes('hindi')) return 'Hindi';
        if (l === 'en' || l.includes('english')) return 'English';
        return 'English';
    }

    /**
     * Convert raw 16-bit linear PCM (mono, 24000Hz) to a standard playable WAV Blob
     * @param {string} base64Pcm - Base64-encoded PCM bytes
     * @param {number} sampleRate - Sample rate (default: 24000)
     * @returns {Blob} - WAV audio Blob
     */
    function pcm16ToWavBlob(base64Pcm, sampleRate = 24000) {
        if (!base64Pcm) return null;

        try {
            // 1. Decode base64 to binary string
            const binaryString = window.atob(base64Pcm);
            const pcmLength = binaryString.length;
            const pcmBuffer = new Uint8Array(pcmLength);
            for (let i = 0; i < pcmLength; i++) {
                pcmBuffer[i] = binaryString.charCodeAt(i);
            }

            // 2. Create 44-byte standard RIFF WAV header
            const numChannels = 1;      // Mono
            const bitsPerSample = 16;   // 16-bit PCM
            const byteRate = sampleRate * numChannels * (bitsPerSample / 8);
            const blockAlign = numChannels * (bitsPerSample / 8);
            const wavHeader = new ArrayBuffer(44);
            const view = new DataView(wavHeader);

            // Chunk ID: 'RIFF'
            view.setUint8(0, 0x52); view.setUint8(1, 0x49); view.setUint8(2, 0x46); view.setUint8(3, 0x46);
            // Chunk Size: 36 + SubChunk2Size
            view.setUint32(4, 36 + pcmLength, true);
            // Format: 'WAVE'
            view.setUint8(8, 0x57); view.setUint8(9, 0x41); view.setUint8(10, 0x56); view.setUint8(11, 0x45);
            // Subchunk1 ID: 'fmt '
            view.setUint8(12, 0x66); view.setUint8(13, 0x6D); view.setUint8(14, 0x74); view.setUint8(15, 0x20);
            // Subchunk1 Size: 16 (for PCM)
            view.setUint32(16, 16, true);
            // Audio Format: 1 (PCM)
            view.setUint16(20, 1, true);
            // Number of Channels
            view.setUint16(22, numChannels, true);
            // Sample Rate
            view.setUint32(24, sampleRate, true);
            // Byte Rate
            view.setUint32(28, byteRate, true);
            // Block Align
            view.setUint16(32, blockAlign, true);
            // Bits Per Sample
            view.setUint16(34, bitsPerSample, true);
            // Subchunk2 ID: 'data'
            view.setUint8(36, 0x64); view.setUint8(37, 0x61); view.setUint8(38, 0x74); view.setUint8(39, 0x61);
            // Subchunk2 Size: pcmLength
            view.setUint32(40, pcmLength, true);

            // 3. Combine header and PCM buffer into WAV Blob
            return new Blob([wavHeader, pcmBuffer], { type: 'audio/wav' });
        } catch (err) {
            console.error("PCM-to-WAV conversion error:", err);
            return null;
        }
    }

    /**
     * Play raw Base64 audio (WAV / MP3 / PCM) from Voice Agent
     * @param {string} base64Audio - Base64 encoded audio data
     * @param {HTMLElement} btnElement - Optional UI button to animate
     * @param {string} mimeType - Optional audio MIME type
     * @returns {Promise<HTMLAudioElement|null>}
     */
    async function playPcmAudio(base64Audio, btnElement = null, mimeType = 'audio/mp3') {
        if (!base64Audio) return null;

        let audioUrl;
        if (mimeType && mimeType.includes('l16')) {
            const wavBlob = pcm16ToWavBlob(base64Audio, 24000);
            if (!wavBlob) return null;
            audioUrl = URL.createObjectURL(wavBlob);
        } else {
            audioUrl = `data:${mimeType || 'audio/mp3'};base64,${base64Audio}`;
        }

        const audio = new Audio(audioUrl);

        if (window.currentAudioPlayer) {
            try {
                window.currentAudioPlayer.pause();
                window.currentAudioPlayer.currentTime = 0;
            } catch (e) {}
        }
        window.currentAudioPlayer = audio;

        if (btnElement) {
            btnElement.classList.add('is-speaking');
            const icon = btnElement.querySelector('[data-lucide], i');
            if (icon) icon.setAttribute('data-lucide', 'square');
            if (window.refreshIcons) window.refreshIcons();
        }

        audio.onended = () => {
            if (btnElement) {
                btnElement.classList.remove('is-speaking');
                const icon = btnElement.querySelector('[data-lucide], i');
                if (icon) icon.setAttribute('data-lucide', 'volume-2');
                if (window.refreshIcons) window.refreshIcons();
            }
            if (audioUrl.startsWith('blob:')) URL.revokeObjectURL(audioUrl);
            if (window.currentAudioPlayer === audio) window.currentAudioPlayer = null;
        };

        audio.onerror = (e) => {
            console.warn("Audio playback error:", e);
            if (btnElement) {
                btnElement.classList.remove('is-speaking');
                const icon = btnElement.querySelector('[data-lucide], i');
                if (icon) icon.setAttribute('data-lucide', 'volume-2');
                if (window.refreshIcons) window.refreshIcons();
            }
            if (audioUrl.startsWith('blob:')) URL.revokeObjectURL(audioUrl);
            if (window.currentAudioPlayer === audio) window.currentAudioPlayer = null;
        };

        try {
            await audio.play();
            return audio;
        } catch (err) {
            console.warn("Autoplay was prevented by browser policy:", err);
            return null;
        }
    }

    /**
     * Send message to Aadhirta Multilingual Voice Agent Engine on Port 5001
     * @param {Object} params
     * @param {string} params.message - User query text
     * @param {string} params.language - Language (English / Telugu / Hindi / auto)
     * @param {boolean} params.regenerate - Whether to regenerate response
     * @param {Array} params.history - Array of { role, content }
     * @returns {Promise<Object>}
     */
    async function sendMessageToN8N({ message, language = 'English', regenerate = false, history = [] }) {
        const payload = {
            message: message || '',
            language: mapLanguage(language),
            regenerate: Boolean(regenerate),
            history: Array.isArray(history) ? history.slice(-10) : []
        };

        console.log("[Aadhirta Voice Agent] Request URL:", N8N_PRIMARY_URL);
        console.log("[Aadhirta Voice Agent] Request Payload:", payload);

        try {
            const response = await fetch(N8N_PRIMARY_URL, {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify(payload)
            });

            console.log("[Aadhirta Voice Agent] HTTP Status:", response.status);

            if (!response.ok) {
                let errBody = null;
                try { errBody = await response.json(); } catch(e) {}
                console.error("[Aadhirta Voice Agent] HTTP Error Response:", errBody || response.statusText);
                return {
                    ok: false,
                    error: (errBody && errBody.error) || 'Unable to connect to the AI backend. Please try again.'
                };
            }

            const responseJson = await response.json();
            console.log("[Aadhirta Voice Agent] Response JSON:", responseJson);

            if (responseJson && responseJson.ok === false) {
                return {
                    ok: false,
                    error: responseJson.error || 'AI generation failed. Please try again.'
                };
            }

            return {
                ok: true,
                text: responseJson.text || responseJson.reply || '',
                language: responseJson.language || payload.language,
                provider: responseJson.provider || 'gemini-2.5-flash',
                audioBase64: responseJson.audioBase64 || null,
                audioMimeType: responseJson.audioMimeType || 'audio/mp3'
            };
        } catch (err) {
            console.error("[Aadhirta Voice Agent] Connection Error:", err);
            return {
                ok: false,
                error: 'Unable to connect to the AI backend. Please make sure the server is running on port 5001.'
            };
        }
    }

    // Export service to global window
    window.N8NService = {
        sendMessageToN8N,
        pcm16ToWavBlob,
        playPcmAudio,
        mapLanguage,
        N8N_PRIMARY_URL
    };

})(window);
