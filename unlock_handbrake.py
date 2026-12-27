#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
unlock_handbrake.py -- "anything goes" patch for HandBrake (1.12.x / git master)

What it does, in libhb (so HandBrakeCLI, the GTK UI and the macOS UI pick it up
automatically) and optionally in the Windows/GTK front-ends:

  1. New output formats
        MPG  (.mpg)   MPEG-1/2 Program Stream        (ffmpeg muxer "mpeg")
        TS   (.ts)    MPEG Transport Stream          (ffmpeg muxer "mpegts")
        M2TS (.m2ts)  Blu-ray style TS, 192B packets (mpegts + mpegts_m2ts_mode)
        H2TS (.h2ts)  TS with forced PSI re-send     (mpegts + resend_headers)
     They show up in the Format dropdown of the GUIs and in `HandBrakeCLI -f`.

  2. Container/video-encoder policy
        MPEG-2 and every H.264 encoder become selectable for MPG/TS/M2TS/H2TS
        FFV1 is restricted to MKV only
        ProRes stays MOV/MKV

  3. Audio passthru
        Every "xxx Passthru" entry plus "Auto Passthru" (= plain copy) is
        allowed in every container.  AAC/AC3/E-AC3/MP3 encoders also gain the
        new TS family so a sane default audio encoder exists for them.

  4. Audio bitrate floor
        "8" is added to the libhb audio bitrate table and the per-codec lower
        limit returned by hb_audio_bitrate_get_limits() is clamped to 8 kbps.

  5. Interlaced encoding (upper / lower field first)
        Driven by the normal encoder options string ("Extra Options" in the
        GUIs, -x / --encopts on the CLI):

            interlaced=tff    top / upper field first
            interlaced=bff    bottom / lower field first
            interlaced=0      progressive (default, unchanged)

        x264 already understands this natively.  For the libavcodec encoders
        (MPEG-2, ProRes, FFV1) the patch translates it into
        AV_CODEC_FLAG_INTERLACED_DCT|AV_CODEC_FLAG_INTERLACED_ME,
        AVCodecContext->field_order and the per-frame
        AV_FRAME_FLAG_INTERLACED / AV_FRAME_FLAG_TOP_FIELD_FIRST flags, and
        sets codecpar->field_order in the muxer.

Usage
    python3 unlock_handbrake.py /path/to/HandBrake            # patch in place
    python3 unlock_handbrake.py /path/to/HandBrake --dry-run  # check anchors
    python3 unlock_handbrake.py /path/to/HandBrake --revert   # restore backups
    python3 unlock_handbrake.py /path/to/HandBrake --gui-win  # also patch C# UI
    python3 unlock_handbrake.py /path/to/HandBrake --gui-gtk  # also patch GTK

Every edited file is backed up as <file>.unlock.bak before the first change.
Re-running on an already patched tree is a no-op (edits are idempotent).
"""

import argparse
import os
import re
import shutil
import sys

BAK = ".unlock.bak"
TAG = "HB_UNLOCK"


class AnchorError(Exception):
    pass


# --------------------------------------------------------------------------
# helpers
# --------------------------------------------------------------------------
def read_text(path):
    with open(path, "r", encoding="utf-8", errors="surrogateescape") as f:
        return f.read()


def write_text(path, text):
    with open(path, "w", encoding="utf-8", errors="surrogateescape") as f:
        f.write(text)


def once(text, old, new, what=""):
    """Replace `old` exactly once.  Raises if 0 or >1 occurrences."""
    n = text.count(old)
    if n != 1:
        raise AnchorError("%s: anchor found %d times (need exactly 1):\n---\n%s\n---"
                          % (what or "edit", n, old[:400]))
    return text.replace(old, new, 1)


def once_re(text, pattern, repl, what="", flags=0):
    new_text, n = re.subn(pattern, repl, text, flags=flags)
    if n != 1:
        raise AnchorError("%s: regex matched %d times (need exactly 1): %s"
                          % (what or "edit", n, pattern[:200]))
    return new_text


def slice_table(text, start_marker, what):
    """Return (head, body, tail) splitting on a C array body."""
    i = text.find(start_marker)
    if i < 0:
        raise AnchorError("%s: table start not found" % what)
    j = text.find("\n};", i)
    if j < 0:
        raise AnchorError("%s: table end not found" % what)
    return text[:i], text[i:j], text[j:]


# --------------------------------------------------------------------------
# libhb/handbrake/common.h
# --------------------------------------------------------------------------
def patch_common_h(src):
    p = os.path.join(src, "libhb", "handbrake", "common.h")
    t = read_text(p)

    if TAG in t:
        return p, "already patched"

    t = once(
        t,
        "#define HB_MUX_MASK      0xFF1001\n"
        "#define HB_MUX_INVALID   0x000000\n",
        "/* %s: extra containers -------------------------------------------\n"
        " * bit 18 (0x040000) MPEG-PS   bit 19 (0x080000) MPEG-TS\n"
        " * bit 23 (0x800000) M2TS      bit  0 (0x000001) H2TS\n"
        " */\n"
        "#define HB_MUX_AV_MPEG   0x040000\n"
        "#define HB_MUX_AV_MPEGTS 0x080000\n"
        "#define HB_MUX_AV_M2TS   0x800000\n"
        "#define HB_MUX_AV_H2TS   0x000001\n"
        "#define HB_MUX_MASK_TSFAMILY (HB_MUX_AV_MPEG|HB_MUX_AV_MPEGTS|HB_MUX_AV_M2TS|HB_MUX_AV_H2TS)\n"
        "#define HB_MUX_MASK      (0xFF1001|HB_MUX_MASK_TSFAMILY)\n"
        "#define HB_MUX_INVALID   0x000000\n" % TAG,
        "common.h HB_MUX_MASK")

    t = once(t,
             "#define HB_MUX_MASK_AV   0x621000\n",
             "#define HB_MUX_MASK_AV   (0x621000|HB_MUX_MASK_TSFAMILY)\n",
             "common.h HB_MUX_MASK_AV")

    t = once(t,
             "#define HB_MUX_WEBM      HB_MUX_AV_WEBM\n",
             "#define HB_MUX_WEBM      HB_MUX_AV_WEBM\n"
             "#define HB_MUX_MPEG      HB_MUX_AV_MPEG\n"
             "#define HB_MUX_TS        HB_MUX_AV_MPEGTS\n"
             "#define HB_MUX_M2TS      HB_MUX_AV_M2TS\n"
             "#define HB_MUX_H2TS      HB_MUX_AV_H2TS\n"
             "\n"
             "/* %s: interlaced output mode (job->interlace_field) */\n"
             "#define HB_INTERLACE_PROGRESSIVE 0\n"
             "#define HB_INTERLACE_TFF         1\n"
             "#define HB_INTERLACE_BFF         2\n" % TAG,
             "common.h HB_MUX defaults")

    t = once(t,
             "    int             mux;\n"
             "    char          * file;\n",
             "    int             mux;\n"
             "    char          * file;\n"
             "\n"
             "    /* %s: 0 progressive, 1 upper/TFF, 2 lower/BFF */\n"
             "    int             interlace_field;\n" % TAG,
             "common.h hb_job_t.interlace_field")

    write_text(p, t)
    return p, "patched"


# --------------------------------------------------------------------------
# libhb/common.c
# --------------------------------------------------------------------------
H264_MPEG2_HINT = ('"H.264', "MPEG-2")

AUDIO_TS_ENC_NAMES = {
    "aac", "av_aac", "ac3", "eac3", "mp3",
}


def _fix_encoder_table(body, kind):
    """Rewrite container masks inside hb_video_encoders[] / hb_audio_encoders[]."""
    out = []
    changed = 0
    for line in body.split("\n"):
        if "HB_MUX" not in line or not line.lstrip().startswith("{"):
            out.append(line)
            continue

        m = re.search(r'\{\s*\{\s*"([^"]*)"\s*,\s*"([^"]*)"', line)
        name, short = (m.group(1), m.group(2)) if m else ("", "")

        if kind == "video":
            if any(h in line for h in H264_MPEG2_HINT):
                if "HB_MUX_MASK_TSFAMILY" not in line:
                    line = re.sub(r'(HB_MUX_[A-Za-z0-9_|]+)(\s*,\s*\})',
                                  r'\1|HB_MUX_MASK_TSFAMILY\2', line, count=1)
                    changed += 1
            if short == "ffv1":
                line = re.sub(r'(?<=,\s)HB_MUX_[A-Za-z0-9_|]+(?=\s*,\s*\})',
                              'HB_MUX_MASK_MKV', line, count=1)
                changed += 1
        else:  # audio
            if short.startswith("copy"):
                line = re.sub(r'(?<=,\s)HB_MUX_[A-Za-z0-9_|]+(?=\s*,\s*\})',
                              'HB_MUX_MASK', line, count=1)
                changed += 1
            elif short in AUDIO_TS_ENC_NAMES:
                if "HB_MUX_MASK_TSFAMILY" not in line:
                    line = re.sub(r'(HB_MUX_[A-Za-z0-9_|]+)(\s*,\s*\})',
                                  r'\1|HB_MUX_MASK_TSFAMILY\2', line, count=1)
                    changed += 1
        out.append(line)
    return "\n".join(out), changed


def patch_common_c(src):
    p = os.path.join(src, "libhb", "common.c")
    t = read_text(p)

    if TAG in t:
        return p, "already patched"

    # ---- generic ids -----------------------------------------------------
    t = once(t,
             "    HB_GID_MUX_WEBM,\n"
             "    HB_GID_MUX_MOV,\n"
             "};\n",
             "    HB_GID_MUX_WEBM,\n"
             "    HB_GID_MUX_MOV,\n"
             "    /* %s */\n"
             "    HB_GID_MUX_MPEG,\n"
             "    HB_GID_MUX_MPEGTS,\n"
             "    HB_GID_MUX_M2TS,\n"
             "    HB_GID_MUX_H2TS,\n"
             "};\n" % TAG,
             "common.c gid enum")

    # ---- container table -------------------------------------------------
    t = once(t,
             '    { { "WebM (avformat)",     "av_webm", "WebM (libavformat)",     "webm", HB_MUX_AV_WEBM, }, NULL, 1, HB_GID_MUX_WEBM, },\n'
             "};\n",
             '    { { "WebM (avformat)",     "av_webm", "WebM (libavformat)",     "webm", HB_MUX_AV_WEBM, }, NULL, 1, HB_GID_MUX_WEBM, },\n'
             "    /* %s: new containers ------------------------------------- */\n"
             '    { { "MPG (.mpg) MPEG Program Stream",    "mpg",  "MPEG-PS (libavformat)",  "mpg",  HB_MUX_AV_MPEG,   }, NULL, 1, HB_GID_MUX_MPEG,   },\n'
             '    { { "TS (.ts) Transport Stream",         "ts",   "MPEG-TS (libavformat)",  "ts",   HB_MUX_AV_MPEGTS, }, NULL, 1, HB_GID_MUX_MPEGTS, },\n'
             '    { { "M2TS (.m2ts) Blu-ray Transport",    "m2ts", "M2TS (libavformat)",     "m2ts", HB_MUX_AV_M2TS,   }, NULL, 1, HB_GID_MUX_M2TS,   },\n'
             '    { { "H2TS (.h2ts) HD Transport Stream",  "h2ts", "H2TS (libavformat)",     "h2ts", HB_MUX_AV_H2TS,   }, NULL, 1, HB_GID_MUX_H2TS,   },\n'
             "};\n" % TAG,
             "common.c hb_containers table")

    # ---- enable the new muxers ------------------------------------------
    t = once(t,
             "        case HB_MUX_AV_MP4:\n"
             "        case HB_MUX_AV_MOV:\n"
             "        case HB_MUX_AV_MKV:\n"
             "        case HB_MUX_AV_WEBM:\n"
             "            return 1;\n",
             "        case HB_MUX_AV_MP4:\n"
             "        case HB_MUX_AV_MOV:\n"
             "        case HB_MUX_AV_MKV:\n"
             "        case HB_MUX_AV_WEBM:\n"
             "        /* %s */\n"
             "        case HB_MUX_AV_MPEG:\n"
             "        case HB_MUX_AV_MPEGTS:\n"
             "        case HB_MUX_AV_M2TS:\n"
             "        case HB_MUX_AV_H2TS:\n"
             "            return 1;\n" % TAG,
             "common.c hb_container_is_enabled")

    # ---- video encoder <-> container masks -------------------------------
    head, body, tail = slice_table(t, "hb_video_encoders[]  =", "hb_video_encoders")
    body, ch = _fix_encoder_table(body, "video")
    if ch == 0:
        raise AnchorError("hb_video_encoders: nothing modified")
    t = head + body + tail

    # ---- audio encoder <-> container masks -------------------------------
    head, body, tail = slice_table(t, "hb_audio_encoders[]  =", "hb_audio_encoders")
    body, ch = _fix_encoder_table(body, "audio")
    if ch == 0:
        raise AnchorError("hb_audio_encoders: nothing modified")
    t = head + body + tail

    # ---- bitrate table: add 8 kbps ---------------------------------------
    t = once(t,
             '    { {   "6",     6, }, NULL, 1, },\n',
             '    { {   "6",     6, }, NULL, 1, },\n'
             '    { {   "8",     8, }, NULL, 1, },   /* %s */\n' % TAG,
             "common.c hb_audio_bitrates 8")

    # ---- bitrate floor ---------------------------------------------------
    t = once(t,
             "    // sanitize max. bitrate\n",
             "    /* %s: allow absurdly low bitrates (down to 8 kbps) */\n"
             "    if (*low > 8)\n"
             "        *low = 8;\n"
             "\n"
             "    // sanitize max. bitrate\n" % TAG,
             "common.c hb_audio_bitrate_get_limits floor")

    # ---- subtitle passthru for the new containers (burn in) --------------
    t = once(t,
             "        // webm can't support subtitles unless they're burned.\n"
             "        // there's ambiguity in the spec about WebVTT... TODO\n"
             "        case HB_MUX_AV_WEBM:\n"
             "            return 0;\n",
             "        /* %s: no text/pgs passthru in MPEG-PS/TS -> burn in */\n"
             "        case HB_MUX_AV_MPEG:\n"
             "        case HB_MUX_AV_MPEGTS:\n"
             "        case HB_MUX_AV_M2TS:\n"
             "        case HB_MUX_AV_H2TS:\n"
             "            return 0;\n"
             "        // webm can't support subtitles unless they're burned.\n"
             "        // there's ambiguity in the spec about WebVTT... TODO\n"
             "        case HB_MUX_AV_WEBM:\n"
             "            return 0;\n" % TAG,
             "common.c hb_subtitle_can_pass")

    write_text(p, t)
    return p, "patched"


# --------------------------------------------------------------------------
# libhb/muxcommon.c
# --------------------------------------------------------------------------
def patch_muxcommon_c(src):
    p = os.path.join(src, "libhb", "muxcommon.c")
    t = read_text(p)

    if TAG in t:
        return p, "already patched"

    t = once(t,
             "            case HB_MUX_AV_MP4:\n"
             "            case HB_MUX_AV_MOV:\n"
             "            case HB_MUX_AV_MKV:\n"
             "            case HB_MUX_AV_WEBM:\n"
             "                mux->m = hb_mux_avformat_init( job );\n",
             "            case HB_MUX_AV_MP4:\n"
             "            case HB_MUX_AV_MOV:\n"
             "            case HB_MUX_AV_MKV:\n"
             "            case HB_MUX_AV_WEBM:\n"
             "            /* %s */\n"
             "            case HB_MUX_AV_MPEG:\n"
             "            case HB_MUX_AV_MPEGTS:\n"
             "            case HB_MUX_AV_M2TS:\n"
             "            case HB_MUX_AV_H2TS:\n"
             "                mux->m = hb_mux_avformat_init( job );\n" % TAG,
             "muxcommon.c muxer dispatch")

    write_text(p, t)
    return p, "patched"


# --------------------------------------------------------------------------
# libhb/muxavformat.c
# --------------------------------------------------------------------------
NEW_CASES = (
    "        /* %s: extra containers */\n"
    "        case HB_MUX_AV_MPEG:\n"
    "        case HB_MUX_AV_MPEGTS:\n"
    "        case HB_MUX_AV_M2TS:\n"
    "        case HB_MUX_AV_H2TS:\n" % TAG
)


def patch_muxavformat_c(src):
    p = os.path.join(src, "libhb", "muxavformat.c")
    t = read_text(p)

    if TAG in t:
        return p, "already patched"

    # ---- metadata key table selector ------------------------------------
    t = once(t,
             "        case HB_MUX_AV_MP4:  meta_mux = META_MUX_MP4; break;\n"
             "        case HB_MUX_AV_MOV:  meta_mux = META_MUX_MOV; break;\n"
             "        case HB_MUX_AV_MKV:  meta_mux = META_MUX_MKV; break;\n"
             "        case HB_MUX_AV_WEBM: meta_mux = META_MUX_WEBM; break;\n",
             "        case HB_MUX_AV_MP4:  meta_mux = META_MUX_MP4; break;\n"
             "        case HB_MUX_AV_MOV:  meta_mux = META_MUX_MOV; break;\n"
             "        case HB_MUX_AV_MKV:  meta_mux = META_MUX_MKV; break;\n"
             "        case HB_MUX_AV_WEBM: meta_mux = META_MUX_WEBM; break;\n"
             "        /* %s */\n"
             "        case HB_MUX_AV_MPEG:\n"
             "        case HB_MUX_AV_MPEGTS:\n"
             "        case HB_MUX_AV_M2TS:\n"
             "        case HB_MUX_AV_H2TS: meta_mux = META_MUX_MKV; break;\n" % TAG,
             "muxavformat.c hb_metadata_key_get_next")

    # ---- language codes: treat like mp4 (raw iso639-2) -------------------
    t = once(t,
             "        case HB_MUX_AV_MP4:\n"
             "        case HB_MUX_AV_MOV:\n"
             "            out = iso639_2;\n"
             "            break;\n",
             "        case HB_MUX_AV_MP4:\n"
             "        case HB_MUX_AV_MOV:\n"
             "        /* %s */\n"
             "        case HB_MUX_AV_MPEG:\n"
             "        case HB_MUX_AV_MPEGTS:\n"
             "        case HB_MUX_AV_M2TS:\n"
             "        case HB_MUX_AV_H2TS:\n"
             "            out = iso639_2;\n"
             "            break;\n" % TAG,
             "muxavformat.c lookup_lang_code")

    # ---- the muxer selection inside avformatInit -------------------------
    t = once(t,
             "        default:\n"
             "        {\n"
             "            hb_error(\"Invalid Mux %x\", job->mux);\n"
             "            goto error;\n"
             "        }\n",
             "        /* %s: extra containers --------------------------------- */\n"
             "        case HB_MUX_AV_MPEG:\n"
             "            // MPEG-1/2 program stream\n"
             "            m->time_base.num = 1;\n"
             "            m->time_base.den = 90000;\n"
             "            muxer_name = \"mpeg\";\n"
             "            meta_mux = META_MUX_MKV;\n"
             "            av_dict_set(&av_opts, \"strict\", \"experimental\", 0);\n"
             "            break;\n"
             "\n"
             "        case HB_MUX_AV_MPEGTS:\n"
             "            // plain transport stream, 188 byte packets\n"
             "            m->time_base.num = 1;\n"
             "            m->time_base.den = 90000;\n"
             "            muxer_name = \"mpegts\";\n"
             "            meta_mux = META_MUX_MKV;\n"
             "            break;\n"
             "\n"
             "        case HB_MUX_AV_M2TS:\n"
             "            // Blu-ray style transport stream, 192 byte packets\n"
             "            m->time_base.num = 1;\n"
             "            m->time_base.den = 90000;\n"
             "            muxer_name = \"mpegts\";\n"
             "            meta_mux = META_MUX_MKV;\n"
             "            av_dict_set(&av_opts, \"mpegts_m2ts_mode\", \"1\", 0);\n"
             "            break;\n"
             "\n"
             "        case HB_MUX_AV_H2TS:\n"
             "            // transport stream with aggressive PSI repetition\n"
             "            m->time_base.num = 1;\n"
             "            m->time_base.den = 90000;\n"
             "            muxer_name = \"mpegts\";\n"
             "            meta_mux = META_MUX_MKV;\n"
             "            av_dict_set(&av_opts, \"mpegts_flags\", \"+resend_headers\", 0);\n"
             "            break;\n"
             "\n"
             "        default:\n"
             "        {\n"
             "            hb_error(\"Invalid Mux %%x\", job->mux);\n"
             "            goto error;\n"
             "        }\n" % TAG,
             "muxavformat.c avformatInit muxer select")

    # ---- tell the muxer / container whether the stream is interlaced -----
    t = once(t,
             "    track->st->codecpar->codec_type = AVMEDIA_TYPE_VIDEO;\n",
             "    track->st->codecpar->codec_type = AVMEDIA_TYPE_VIDEO;\n"
             "\n"
             "    /* %s: propagate the chosen field order to the muxer so that\n"
             "     * matroska FieldOrder / mov fiel / TS descriptors are correct */\n"
             "    if (job->interlace_field == HB_INTERLACE_TFF)\n"
             "        track->st->codecpar->field_order = AV_FIELD_TT;\n"
             "    else if (job->interlace_field == HB_INTERLACE_BFF)\n"
             "        track->st->codecpar->field_order = AV_FIELD_BB;\n"
             "    else\n"
             "        track->st->codecpar->field_order = AV_FIELD_PROGRESSIVE;\n" % TAG,
             "muxavformat.c codecpar->field_order")

    write_text(p, t)
    return p, "patched"


# --------------------------------------------------------------------------
# libhb/encavcodec.c
# --------------------------------------------------------------------------
INTERLACE_HELPER = r'''
/* %(tag)s: begin -----------------------------------------------------------
 * Interlaced encoding for the libavcodec encoders (MPEG-2, ProRes, FFV1 and
 * the libavcodec H.264/H.265 encoders).
 *
 * The encoder options string ("Extra Options" in the GUIs, -x on the CLI) may
 * contain:
 *      interlaced=tff     top / upper field first
 *      interlaced=bff     bottom / lower field first
 *      interlaced=0       progressive (default)
 * as well as the plain x264 style switches  tff=1 / bff=1.
 *
 * The keys are removed from the dictionary so libavcodec does not complain
 * about unknown options.
 * ------------------------------------------------------------------------ */
static void hb_unlock_apply_interlace(hb_job_t *job, AVCodecContext *context,
                                      hb_dict_t *opts)
{
    hb_value_t *val;
    char *str = NULL;
    int mode = HB_INTERLACE_PROGRESSIVE;

    val = hb_dict_get(opts, "interlaced");
    if (val != NULL)
    {
        str = hb_value_get_string_xform(val);
    }
    else if ((val = hb_dict_get(opts, "tff")) != NULL)
    {
        str = hb_value_get_string_xform(val);
        if (str != NULL && (str[0] == '1' || !strcasecmp(str, "true")))
        {
            free(str);
            str = NULL;
            mode = HB_INTERLACE_TFF;
        }
    }
    else if ((val = hb_dict_get(opts, "bff")) != NULL)
    {
        str = hb_value_get_string_xform(val);
        if (str != NULL && (str[0] == '1' || !strcasecmp(str, "true")))
        {
            free(str);
            str = NULL;
            mode = HB_INTERLACE_BFF;
        }
    }

    if (str != NULL)
    {
        if (!strcasecmp(str, "tff") || !strcasecmp(str, "upper") ||
            !strcasecmp(str, "top") || !strcasecmp(str, "1") ||
            !strcasecmp(str, "true") || !strcasecmp(str, "yes"))
        {
            mode = HB_INTERLACE_TFF;
        }
        else if (!strcasecmp(str, "bff") || !strcasecmp(str, "lower") ||
                 !strcasecmp(str, "bottom"))
        {
            mode = HB_INTERLACE_BFF;
        }
        else
        {
            mode = HB_INTERLACE_PROGRESSIVE;
        }
        free(str);
    }

    hb_dict_remove(opts, "interlaced");
    hb_dict_remove(opts, "tff");
    hb_dict_remove(opts, "bff");

    job->interlace_field = mode;

    if (mode == HB_INTERLACE_PROGRESSIVE)
    {
        return;
    }

    context->flags |= AV_CODEC_FLAG_INTERLACED_DCT | AV_CODEC_FLAG_INTERLACED_ME;
    context->field_order = (mode == HB_INTERLACE_TFF) ? AV_FIELD_TT : AV_FIELD_BB;

    hb_log("encavcodec: interlaced encoding enabled, %%s field first",
           (mode == HB_INTERLACE_TFF) ? "upper (top)" : "lower (bottom)");
}
/* %(tag)s: end */

''' % {"tag": TAG}


def patch_encavcodec_c(src):
    p = os.path.join(src, "libhb", "encavcodec.c")
    t = read_text(p)

    if TAG in t:
        return p, "already patched"

    # ---- helper + call ---------------------------------------------------
    t = once(t,
             "static int apply_encoder_options(hb_job_t *job, AVCodecContext *context, AVDictionary **av_opts)\n"
             "{\n"
             "#if HB_PROJECT_FEATURE_QSV\n",
             INTERLACE_HELPER +
             "static int apply_encoder_options(hb_job_t *job, AVCodecContext *context, AVDictionary **av_opts)\n"
             "{\n"
             "#if HB_PROJECT_FEATURE_QSV\n",
             "encavcodec.c helper")

    t = once(t,
             "    else\n"
             "    {\n"
             "        lavc_opts = hb_dict_init();\n"
             "    }\n"
             "\n"
             "    switch (job->vcodec)\n",
             "    else\n"
             "    {\n"
             "        lavc_opts = hb_dict_init();\n"
             "    }\n"
             "\n"
             "    /* %s: interlaced flag from the encoder options */\n"
             "    hb_unlock_apply_interlace(job, context, lavc_opts);\n"
             "\n"
             "    switch (job->vcodec)\n" % TAG,
             "encavcodec.c helper call")

    # ---- per frame interlaced flags --------------------------------------
    t = once(t,
             "    if (key_frame)\n"
             "    {\n"
             "        frame.pict_type = AV_PICTURE_TYPE_I;\n"
             "        frame.flags = AV_FRAME_FLAG_KEY;\n"
             "    }\n"
             "    else\n"
             "    {\n"
             "        frame.pict_type = AV_PICTURE_TYPE_NONE;\n"
             "        frame.flags = 0;\n"
             "    }\n",
             "    if (key_frame)\n"
             "    {\n"
             "        frame.pict_type = AV_PICTURE_TYPE_I;\n"
             "        frame.flags = AV_FRAME_FLAG_KEY;\n"
             "    }\n"
             "    else\n"
             "    {\n"
             "        frame.pict_type = AV_PICTURE_TYPE_NONE;\n"
             "        frame.flags = 0;\n"
             "    }\n"
             "\n"
             "    /* %s: interlaced frame signalling (MPEG-2 / ProRes / FFV1) */\n"
             "    if (pv->job->interlace_field == HB_INTERLACE_TFF)\n"
             "    {\n"
             "        frame.flags |= AV_FRAME_FLAG_INTERLACED | AV_FRAME_FLAG_TOP_FIELD_FIRST;\n"
             "    }\n"
             "    else if (pv->job->interlace_field == HB_INTERLACE_BFF)\n"
             "    {\n"
             "        frame.flags |= AV_FRAME_FLAG_INTERLACED;\n"
             "    }\n" % TAG,
             "encavcodec.c frame flags")

    write_text(p, t)
    return p, "patched"


# --------------------------------------------------------------------------
# libhb/encx264.c  (x264 understands "interlaced=" natively; we only need to
#                   tell the muxer what field order was chosen)
# --------------------------------------------------------------------------
def patch_encx264_c(src):
    p = os.path.join(src, "libhb", "encx264.c")
    t = read_text(p)

    if TAG in t:
        return p, "already patched"

    t = once(t,
             '    hb_deep_log( 2, "encx264: opening libx264 (pass %d)", job->pass_id );\n',
             "    /* " + TAG + ": hand the chosen field order to the muxer */\n"
             "    if (param.b_interlaced)\n"
             "    {\n"
             "        job->interlace_field = param.b_tff ? HB_INTERLACE_TFF\n"
             "                                           : HB_INTERLACE_BFF;\n"
             '        hb_log("encx264: interlaced encoding enabled, %s field first",\n'
             '               param.b_tff ? "upper (top)" : "lower (bottom)");\n'
             "    }\n"
             "    else\n"
             "    {\n"
             "        job->interlace_field = HB_INTERLACE_PROGRESSIVE;\n"
             "    }\n"
             "\n"
             '    hb_deep_log( 2, "encx264: opening libx264 (pass %d)", job->pass_id );\n',
             "encx264.c field order reporting")

    write_text(p, t)
    return p, "patched"


# --------------------------------------------------------------------------
# optional: Windows (C#/WPF) UI format enum
# --------------------------------------------------------------------------
def patch_gui_win(src):
    p = os.path.join(src, "win", "CS", "HandBrakeWPF", "Services", "Encode",
                     "Model", "Models", "OutputFormat.cs")
    if not os.path.exists(p):
        return p, "not found, skipped"
    t = read_text(p)
    if TAG in t:
        return p, "already patched"

    t = once(t,
             '        [DisplayName("WebM")]\n'
             '        [ShortName("av_webm")]\n'
             "        WebM\n"
             "    }\n",
             '        [DisplayName("WebM")]\n'
             '        [ShortName("av_webm")]\n'
             "        WebM,\n"
             "\n"
             "        // %s: the four extra containers provided by libhb\n"
             '        [DisplayName("MPG")]\n'
             '        [ShortName("mpg")]\n'
             "        Mpg,\n"
             "\n"
             '        [DisplayName("TS")]\n'
             '        [ShortName("ts")]\n'
             "        Ts,\n"
             "\n"
             '        [DisplayName("M2TS")]\n'
             '        [ShortName("m2ts")]\n'
             "        M2ts,\n"
             "\n"
             '        [DisplayName("H2TS")]\n'
             '        [ShortName("h2ts")]\n'
             "        H2ts\n"
             "    }\n" % TAG,
             "OutputFormat.cs enum")
    write_text(p, t)
    return p, "patched"


# --------------------------------------------------------------------------
# optional: GTK UI output extension list
# --------------------------------------------------------------------------
def patch_gui_gtk(src):
    p = os.path.join(src, "gtk", "src", "callbacks.c")
    if not os.path.exists(p):
        return p, "not found, skipped"
    t = read_text(p)
    if TAG in t:
        return p, "already patched"

    t = once(t,
             '    static const char *containers[] = {".mkv", ".mp4", ".m4v", ".webm", ".error", NULL};\n',
             '    /* %s: extra output extensions */\n'
             '    static const char *containers[] = {".mkv", ".mp4", ".m4v", ".webm",\n'
             '                                      ".mpg", ".ts", ".m2ts", ".h2ts",\n'
             '                                      ".error", NULL};\n' % TAG,
             "gtk callbacks.c extension list")
    write_text(p, t)
    return p, "patched"


# --------------------------------------------------------------------------
JOBS = [
    (os.path.join("libhb", "handbrake", "common.h"), patch_common_h),
    (os.path.join("libhb", "common.c"),             patch_common_c),
    (os.path.join("libhb", "muxcommon.c"),          patch_muxcommon_c),
    (os.path.join("libhb", "muxavformat.c"),        patch_muxavformat_c),
    (os.path.join("libhb", "encavcodec.c"),         patch_encavcodec_c),
    (os.path.join("libhb", "encx264.c"),            patch_encx264_c),
]
JOB_WIN = (os.path.join("win", "CS", "HandBrakeWPF", "Services", "Encode",
                        "Model", "Models", "OutputFormat.cs"), patch_gui_win)
JOB_GTK = (os.path.join("gtk", "src", "callbacks.c"), patch_gui_gtk)


def backup(path):
    b = path + BAK
    if not os.path.exists(b):
        shutil.copy2(path, b)


def revert(src, extra_files):
    n = 0
    for rel, _ in JOBS:
        p = os.path.join(src, rel)
        b = p + BAK
        if os.path.exists(b):
            shutil.move(b, p)
            print("  restored %s" % rel)
            n += 1
    for p in extra_files:
        b = p + BAK
        if os.path.exists(b):
            shutil.move(b, p)
            print("  restored %s" % p)
            n += 1
    print("%d file(s) reverted." % n)


INSTALLED_HINTS = ("HandBrakeCLI.exe", "HandBrake.exe", "hb.dll",
                   "HandBrakeCLI", "libhb.dll", "HandBrake")

MSG_INSTALLED = """\
error: %(src)s is an *installed* HandBrake (binaries), not a source tree.

  This patch cannot be applied to installed binaries.  Stock HandBrake has no
  MPEG-PS / MPEG-TS muxer in libhb at all (hb_containers[] only knows
  av_mp4/mp4v2/av_mov/av_mkv/libmkv/av_webm), so the four formats are new code,
  not a flipped byte - and the libavcodec interlaced wiring is code too.
  You need to patch the source and build once.

  1) get the source:
         python unlock_handbrake.py --get-source C:\\hb\\HandBrake-1.12.0
  2) patch it (dry run first, it tells you if an anchor moved):
         python unlock_handbrake.py C:\\hb\\HandBrake-1.12.0 --dry-run --gui-win
         python unlock_handbrake.py C:\\hb\\HandBrake-1.12.0 --gui-win
  3) build:
         Windows CLI+libhb  -> handbrake.fr/docs/en/latest/developer/build-windows.html
                               (cross-compile in WSL2: ./build_windows_wsl.sh does
                                the whole thing: deps, toolchain, patch, build)
         Windows GUI        -> open win\\CS\\HandBrake.sln in Visual Studio,
                               Build Solution, drop the new hb.dll next to it

  Want something *now* without building?  Interlaced H.264 already works in the
  stock Windows GUI: pick H.264 (x264), MP4 or MKV, and type
        interlaced=tff
  (or interlaced=bff) into the "Extra Options" box on the Video tab.  Turn
  Decomb / Comb Detect off first, or HandBrake wipes the fields before encoding.
"""


def get_source(dest, version):
    """Download the HandBrake source archive from GitHub and extract it."""
    import tarfile
    import urllib.request

    url = ("https://github.com/HandBrake/HandBrake/archive/refs/tags/%s.tar.gz"
           % version)
    os.makedirs(dest, exist_ok=True)
    tgz = os.path.join(dest, "HandBrake-%s-source.tar.gz" % version)

    print("downloading %s" % url)
    with urllib.request.urlopen(url) as r, open(tgz, "wb") as f:
        shutil.copyfileobj(r, f)
    print("saved %s (%.1f MB)" % (tgz, os.path.getsize(tgz) / 1e6))

    print("extracting ...")
    with tarfile.open(tgz, "r:gz") as t:
        try:
            t.extractall(dest, filter="data")
        except TypeError:            # python < 3.12
            t.extractall(dest)
    root = os.path.join(dest, "HandBrake-%s" % version)
    if not os.path.isdir(os.path.join(root, "libhb")):
        sys.exit("error: extraction produced no libhb/ (looked in %s)" % root)
    print("\nsource tree ready:  %s" % root)
    print("now run:  python unlock_handbrake.py \"%s\" --gui-win" % root)
    return root


def main():
    ap = argparse.ArgumentParser(description="HandBrake unlock patch")
    ap.add_argument("src", nargs="?", default=None,
                    help="path to the HandBrake *source* tree")
    ap.add_argument("--get-source", metavar="DIR", default=None,
                    help="download + extract the HandBrake source into DIR")
    ap.add_argument("--version", default="1.12.0",
                    help="HandBrake version for --get-source (default 1.12.0)")
    ap.add_argument("--dry-run", action="store_true",
                    help="only verify that every anchor exists")
    ap.add_argument("--revert", action="store_true",
                    help="restore the .unlock.bak backups")
    ap.add_argument("--gui-win", action="store_true",
                    help="also patch the Windows C# UI format enum")
    ap.add_argument("--gui-gtk", action="store_true",
                    help="also patch the GTK output extension list")
    args = ap.parse_args()

    if args.get_source:
        get_source(os.path.abspath(args.get_source), args.version)
        return

    if args.src is None:
        ap.error("no source tree given (use --get-source DIR to download one)")

    src = os.path.abspath(args.src)
    if not os.path.isdir(os.path.join(src, "libhb")):
        if any(os.path.exists(os.path.join(src, f)) for f in INSTALLED_HINTS):
            sys.exit(MSG_INSTALLED % {"src": src})
        sys.exit("error: %s contains no libhb/ and no HandBrake binaries "
                 "either - point me at an extracted source tree, or use "
                 "--get-source DIR to fetch one" % src)

    extras = []
    if args.revert:
        revert(src, [
            os.path.join(src, "win", "CS", "HandBrakeWPF", "Services",
                         "Encode", "Model", "Models", "OutputFormat.cs"),
            os.path.join(src, "gtk", "src", "callbacks.c"),
        ])
        return

    jobs = list(JOBS)
    if args.gui_win:
        jobs.append(JOB_WIN)
    if args.gui_gtk:
        jobs.append(JOB_GTK)

    ok = True
    for rel, fn in jobs:
        try:
            path = os.path.join(src, rel)
            if args.dry_run:
                path, status = _dry(fn, src)
            else:
                if not os.path.exists(path):
                    print("[%-16s] %s" % ("not found", rel))
                    continue
                backup(path)          # <-- before any byte is changed
                path, status = fn(src)
            print("[%-16s] %s" % (status, rel))
        except AnchorError as e:
            ok = False
            print("[FAIL            ] %s\n%s" % (rel, e))
        except FileNotFoundError as e:
            ok = False
            print("[MISSING         ] %s (%s)" % (rel, e))

    if args.dry_run:
        print("\n(dry run: nothing was written)")
    if not ok:
        sys.exit(1)
    print("\nAll edits applied." if not args.dry_run else "\nAll anchors OK.")


def _dry(fn, src):
    """Call the patch function against a temporary tree, then throw it away."""
    import tempfile
    tmp = tempfile.mkdtemp(prefix="hbunlock")
    try:
        for root, dirs, files in os.walk(os.path.join(src, "libhb")):
            rel = os.path.relpath(root, src)
            os.makedirs(os.path.join(tmp, rel), exist_ok=True)
            for f in files:
                shutil.copy2(os.path.join(root, f), os.path.join(tmp, rel, f))
        for sub in (os.path.join("win", "CS", "HandBrakeWPF", "Services",
                                 "Encode", "Model", "Models"),
                    os.path.join("gtk", "src")):
            s = os.path.join(src, sub)
            if os.path.isdir(s):
                d = os.path.join(tmp, sub)
                os.makedirs(d, exist_ok=True)
                for f in os.listdir(s):
                    if f.endswith((".cs", ".c")):
                        shutil.copy2(os.path.join(s, f), os.path.join(d, f))
        return fn(tmp)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    main()
