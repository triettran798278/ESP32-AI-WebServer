"""
TTS reporting is integrated into the ConnectionHandler class.

Reporting includes:
1. Each connection has its own report queue and worker thread
2. The report thread lifecycle is bound to the connection object
3. Use ConnectionHandler.enqueue_tts_report to enqueue reports

See core/connection.py for implementation details.
"""

import time
import opuslib_next

from config.manage_api_client import report as manage_report

TAG = __name__


async def report(conn, type, text, opus_data, report_time):
    """Execute chat history reporting

    Args:
        conn: Connection object
        type: Report type (1 for user, 2 for agent)
        text: Synthesized text
        opus_data: Opus audio data
        report_time: Report timestamp
    """
    try:
        if opus_data:
            audio_data = opus_to_wav(conn, opus_data)
        else:
            audio_data = None
        # Execute async report
        await manage_report(
            mac_address=conn.device_id,
            session_id=conn.session_id,
            chat_type=type,
            content=text,
            audio=audio_data,
            report_time=report_time,
        )
    except Exception as e:
        conn.logger.bind(tag=TAG).error(f"Chat history report failed: {e}")


def opus_to_wav(conn, opus_data):
    """Convert Opus data to a WAV byte stream

    Args:
        output_dir: Output directory (retained for interface compatibility)
        opus_data: Opus audio data

    Returns:
        bytes: WAV audio data
    """
    decoder = None
    try:
        decoder = opuslib_next.Decoder(16000, 1)  # 16kHz, mono
        pcm_data = []

        for opus_packet in opus_data:
            try:
                pcm_frame = decoder.decode(opus_packet, 960)  # 960 samples = 60ms
                pcm_data.append(pcm_frame)
            except opuslib_next.OpusError as e:
                conn.logger.bind(tag=TAG).error(f"Opus decode error: {e}", exc_info=True)

        if not pcm_data:
            raise ValueError("No valid PCM data")

        # Create WAV header
        pcm_data_bytes = b"".join(pcm_data)
        num_samples = len(pcm_data_bytes) // 2  # 16-bit samples

        # WAV header
        wav_header = bytearray()
        wav_header.extend(b"RIFF")  # ChunkID
        wav_header.extend((36 + len(pcm_data_bytes)).to_bytes(4, "little"))  # ChunkSize
        wav_header.extend(b"WAVE")  # Format
        wav_header.extend(b"fmt ")  # Subchunk1ID
        wav_header.extend((16).to_bytes(4, "little"))  # Subchunk1Size
        wav_header.extend((1).to_bytes(2, "little"))  # AudioFormat (PCM)
        wav_header.extend((1).to_bytes(2, "little"))  # NumChannels
        wav_header.extend((16000).to_bytes(4, "little"))  # SampleRate
        wav_header.extend((32000).to_bytes(4, "little"))  # ByteRate
        wav_header.extend((2).to_bytes(2, "little"))  # BlockAlign
        wav_header.extend((16).to_bytes(2, "little"))  # BitsPerSample
        wav_header.extend(b"data")  # Subchunk2ID
        wav_header.extend(len(pcm_data_bytes).to_bytes(4, "little"))  # Subchunk2Size

        # Return complete WAV data
        return bytes(wav_header) + pcm_data_bytes
    finally:
        if decoder is not None:
            try:
                del decoder
            except Exception as e:
                conn.logger.bind(tag=TAG).debug(f"Error releasing decoder resource: {e}")


def enqueue_tts_report(conn, text, opus_data):
    if not conn.read_config_from_api or conn.need_bind or not conn.report_tts_enable:
        return
    if conn.chat_history_conf == 0:
        return
    """Enqueue TTS data for reporting

    Args:
        conn: Connection object
        text: Synthesized text
        opus_data: Opus audio data
    """
    try:
        # Use connection queue, passing text and binary data instead of file path
        if conn.chat_history_conf == 2:
            conn.report_queue.put((2, text, opus_data, int(time.time())))
            conn.logger.bind(tag=TAG).debug(
                f"TTS data enqueued for reporting: {conn.device_id}, audio size: {len(opus_data)} "
            )
        else:
            conn.report_queue.put((2, text, None, int(time.time())))
            conn.logger.bind(tag=TAG).debug(
                f"TTS data enqueued for reporting: {conn.device_id}, audio excluded"
            )
    except Exception as e:
        conn.logger.bind(tag=TAG).error(f"Failed to enqueue TTS report: {text}, {e}")


def enqueue_asr_report(conn, text, opus_data):
    if not conn.read_config_from_api or conn.need_bind or not conn.report_asr_enable:
        return
    if conn.chat_history_conf == 0:
        return
    """Enqueue ASR data for reporting

    Args:
        conn: Connection object
        text: Synthesized text
        opus_data: Opus audio data
    """
    try:
        # Use connection queue, passing text and binary data instead of file path
        if conn.chat_history_conf == 2:
            conn.report_queue.put((1, text, opus_data, int(time.time())))
            conn.logger.bind(tag=TAG).debug(
                f"ASR data enqueued for reporting: {conn.device_id}, audio size: {len(opus_data)} "
            )
        else:
            conn.report_queue.put((1, text, None, int(time.time())))
            conn.logger.bind(tag=TAG).debug(
                f"ASR data enqueued for reporting: {conn.device_id}, audio excluded"
            )
    except Exception as e:
        conn.logger.bind(tag=TAG).debug(f"Failed to enqueue ASR report: {text}, {e}")
