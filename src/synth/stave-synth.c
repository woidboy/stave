/* stave-synth.c - tiny offline synthesizer for Stave
 *
 * Renders note and metronome-click events into a mono 16-bit PCM buffer.
 * Kept in C so playback preparation stays fast on phone CPUs and the app
 * does not depend on numpy (whose wheels are tied to one Python version).
 *
 * SPDX-License-Identifier: GPL-3.0-or-later
 */
#include <math.h>
#include <stdint.h>
#include <stdlib.h>

typedef struct {
  double start;   /* seconds from buffer start */
  double dur;     /* seconds the note is held   */
  int    pitch;   /* MIDI pitch                 */
  float  gain;    /* 0..1                       */
} StaveNote;

typedef struct {
  double time;    /* seconds from buffer start */
  int    accent;  /* 1 = first beat of the bar */
  float  gain;    /* 0..1                      */
} StaveClick;

#define N_HARMONICS 5
static const float harmonic_amp[N_HARMONICS] = { 1.0f, 0.45f, 0.22f, 0.11f, 0.05f };

static void
add_note (float *buf, long n_out, int sr, const StaveNote *note)
{
  const double freq = 440.0 * pow (2.0, (note->pitch - 69) / 12.0);
  const long start = (long) llround (note->start * sr);
  const long hold = (long) (note->dur * sr);
  const long release = (long) (0.12 * sr);
  const long attack = (long) (0.004 * sr) + 1;
  const long total = hold + release;
  /* Higher notes die away faster, like a plucked or struck string. */
  const double decay = 1.2 + freq / 600.0;

  double c[N_HARMONICS], s[N_HARMONICS], rc[N_HARMONICS], rs[N_HARMONICS];
  double hdecay[N_HARMONICS], henv[N_HARMONICS];
  int n_h = 0;

  if (start >= n_out || total <= 0)
    return;

  for (int k = 0; k < N_HARMONICS; k++)
    {
      double f = freq * (k + 1);
      if (f > sr * 0.45)
        break;
      double w = 2.0 * M_PI * f / sr;
      c[k] = 1.0; s[k] = 0.0;           /* oscillator state: angle 0 */
      rc[k] = cos (w); rs[k] = sin (w); /* per-sample rotation       */
      hdecay[k] = exp (-decay * 0.6 * k / sr);
      henv[k] = harmonic_amp[k];
      n_h++;
    }

  const double body_decay = exp (-decay / sr);
  double body = 1.0;

  for (long i = 0; i < total; i++)
    {
      long pos = start + i;
      if (pos >= n_out)
        break;

      double env = 0.35 + 0.65 * body;
      if (i < attack)
        env *= (double) i / attack;
      if (i >= hold)
        env *= 1.0 - (double) (i - hold) / release;

      double v = 0.0;
      for (int k = 0; k < n_h; k++)
        {
          v += henv[k] * s[k];
          double nc = c[k] * rc[k] - s[k] * rs[k];
          double ns = s[k] * rc[k] + c[k] * rs[k];
          c[k] = nc; s[k] = ns;
          henv[k] *= hdecay[k];
        }
      body *= body_decay;

      if (pos >= 0)
        buf[pos] += (float) (v * env * note->gain * 0.22);
    }
}

static void
add_click (float *buf, long n_out, int sr, const StaveClick *click)
{
  const long start = (long) llround (click->time * sr);
  const long len = (long) (0.03 * sr);
  const double freq = click->accent ? 1760.0 : 1320.0;
  const double amp = (click->accent ? 0.9 : 0.6) * click->gain;
  const double w = 2.0 * M_PI * freq / sr;
  const double d = exp (-180.0 / sr);
  double env = 1.0;

  for (long i = 0; i < len; i++)
    {
      long pos = start + i;
      if (pos >= n_out)
        break;
      if (pos >= 0)
        buf[pos] += (float) (amp * env * sin (w * i));
      env *= d;
    }
}

/* Returns 0 on success, -1 on allocation failure. */
int
stave_render (const StaveNote *notes, int n_notes,
              const StaveClick *clicks, int n_clicks,
              int sample_rate, int16_t *out, long n_out)
{
  float *buf = calloc ((size_t) n_out, sizeof (float));
  float peak = 0.0f;

  if (buf == NULL)
    return -1;

  for (int i = 0; i < n_notes; i++)
    add_note (buf, n_out, sample_rate, &notes[i]);
  for (int i = 0; i < n_clicks; i++)
    add_click (buf, n_out, sample_rate, &clicks[i]);

  for (long i = 0; i < n_out; i++)
    {
      float a = fabsf (buf[i]);
      if (a > peak)
        peak = a;
    }

  /* Only ever scale down, so quiet pieces are not boosted. */
  float scale = peak > 0.95f ? 0.95f / peak : 1.0f;
  for (long i = 0; i < n_out; i++)
    out[i] = (int16_t) lrintf (buf[i] * scale * 32767.0f);

  free (buf);
  return 0;
}
