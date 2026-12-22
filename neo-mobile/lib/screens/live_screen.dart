import 'dart:async';

import 'package:flutter/material.dart';

import '../config/theme.dart';
import '../providers/chat_provider.dart';
import '../services/core_api.dart';
import '../services/live_voice.dart';
import '../widgets/common/glass.dart';

class LiveScreen extends StatefulWidget {
  const LiveScreen({super.key, required this.chat});
  final ChatProvider chat;

  @override
  State<LiveScreen> createState() => _LiveScreenState();
}

class _LiveScreenState extends State<LiveScreen> with WidgetsBindingObserver {
  LiveVoice? _voice;
  String _status = 'Conectando…';
  String? _transcript;
  bool _inTurn = false;
  bool _leaving = false;
  bool _voiceError = false;

  @override
  void initState() {
    super.initState();
    WidgetsBinding.instance.addObserver(this);
    _start();
  }

  Future<void> _start() async {
    final endpoint = widget.chat.server.voice;
    if (endpoint == null) return;
    try {
      final key = await widget.chat.auth.voiceKey(endpoint);
      if (!mounted || _leaving) return;
      final voice = LiveVoice(endpoint, key);
      _voice = voice;
      await voice.start(
        onTranscript: _onTranscript,
        onStatus: (status) {
          if (!mounted || _leaving) return;
          setState(() {
            _voiceError = true;
            _status = status;
          });
        },
      );
      if (mounted && !_leaving && !_voiceError) {
        setState(() => _status = 'Conversa por voz com o Neo');
      }
    } catch (e) {
      if (mounted && !_leaving) setState(() => _status = plainError(e));
    }
  }

  Future<void> _onTranscript(Json event) async {
    if (_leaving || _inTurn || !mounted) return;
    final text = (event['text'] as String? ?? '').trim();
    setState(() => _transcript = text.isEmpty ? null : text);
    if (event['type'] != 'final' || text.isEmpty) return;
    final voice = _voice!;
    _inTurn = true;
    voice.paused = true;
    setState(() => _status = 'Pensando…');
    try {
      final response = await widget.chat.send(text, voiceInput: event);
      if (_leaving || !mounted) return;
      if (response == null) {
        setState(
          () => _status =
              widget.chat.error ?? 'Não foi possível concluir o turno.',
        );
        return;
      }
      setState(() => _status = 'Neo está falando…');
      await voice.speak(response);
      if (mounted && !_leaving && !_voiceError) {
        setState(() {
          _status = 'Conversa por voz com o Neo';
          _transcript = null;
        });
      }
    } catch (e) {
      if (mounted && !_leaving) setState(() => _status = plainError(e));
    } finally {
      _inTurn = false;
      voice.paused = false;
    }
  }

  Future<void> _end() async {
    if (_leaving) return;
    _leaving = true;
    if (_inTurn) await widget.chat.stop();
    await _release();
    if (mounted) Navigator.of(context).pop();
  }

  Future<void> _release() async {
    final voice = _voice;
    _voice = null;
    if (voice == null) return;
    try {
      await voice.close();
    } catch (_) {
      // The native recorder may have closed when the app lost focus.
    }
  }

  @override
  void didChangeAppLifecycleState(AppLifecycleState state) {
    if (state == AppLifecycleState.paused) unawaited(_end());
  }

  @override
  void dispose() {
    WidgetsBinding.instance.removeObserver(this);
    _leaving = true;
    if (_inTurn) unawaited(widget.chat.stop());
    unawaited(_release());
    super.dispose();
  }

  @override
  Widget build(BuildContext context) => Scaffold(
    body: SafeArea(
      child: Padding(
        padding: const EdgeInsets.fromLTRB(24, 7, 24, 25),
        child: Column(
          children: [
            Row(
              children: [
                const Expanded(
                  child: Text(
                    'Neo',
                    style: TextStyle(fontSize: 20, fontWeight: FontWeight.w700),
                  ),
                ),
                GlassButton(
                  asset: Art.close,
                  label: 'Fechar Live',
                  onTap: _end,
                ),
              ],
            ),
            Expanded(
              child: Stack(
                alignment: Alignment.center,
                clipBehavior: Clip.none,
                children: [
                  const Positioned(child: NeoArt(Art.liveGlow)),
                  Column(
                    mainAxisSize: MainAxisSize.min,
                    children: [
                      Glass(
                        radius: 74,
                        child: SizedBox(
                          width: 148,
                          height: 148,
                          child: Row(
                            mainAxisAlignment: MainAxisAlignment.center,
                            children: [
                              for (final height in [
                                17.0,
                                32.0,
                                52.0,
                                68.0,
                                48.0,
                                31.0,
                                16.0,
                              ])
                                Container(
                                  width: 5,
                                  height: height,
                                  margin: const EdgeInsets.symmetric(
                                    horizontal: 3,
                                  ),
                                  decoration: BoxDecoration(
                                    color: NeoColors.text,
                                    borderRadius: BorderRadius.circular(3),
                                  ),
                                ),
                            ],
                          ),
                        ),
                      ),
                      const SizedBox(height: 12),
                      const Text(
                        'Live',
                        style: TextStyle(
                          fontSize: 39,
                          fontWeight: FontWeight.w700,
                        ),
                      ),
                      const SizedBox(height: 8),
                      Text(
                        _status,
                        textAlign: TextAlign.center,
                        style: const TextStyle(color: NeoColors.muted),
                      ),
                      if (_transcript != null)
                        Padding(
                          padding: const EdgeInsets.only(top: 15),
                          child: Text(
                            _transcript!,
                            textAlign: TextAlign.center,
                            maxLines: 3,
                            overflow: TextOverflow.ellipsis,
                          ),
                        ),
                    ],
                  ),
                ],
              ),
            ),
            GlassButton(
              label: 'Encerrar Live',
              onTap: _end,
              lit: true,
              size: 52,
              width: 191,
              child: const Text(
                'Encerrar Live',
                style: TextStyle(fontWeight: FontWeight.w600),
              ),
            ),
            SizedBox(height: MediaQuery.sizeOf(context).height * .062),
          ],
        ),
      ),
    ),
  );
}
