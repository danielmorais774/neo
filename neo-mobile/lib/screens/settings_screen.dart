import 'package:flutter/foundation.dart';
import 'package:flutter/material.dart';
import 'package:flutter/services.dart';

import '../config/app_config.dart';
import '../config/theme.dart';
import '../providers/chat_provider.dart';
import '../widgets/common/glass.dart';

class SettingsScreen extends StatefulWidget {
  const SettingsScreen({super.key, required this.chat, this.topInset = 0});
  final ChatProvider chat;
  final double topInset;

  @override
  State<SettingsScreen> createState() => _SettingsScreenState();
}

class _SettingsScreenState extends State<SettingsScreen> {
  static const _voiceActivity = MethodChannel('neo_mobile/voice_activity');

  final _form = GlobalKey<FormState>();
  late final TextEditingController _host;
  late final TextEditingController _grpc;
  late final TextEditingController _http;
  late final TextEditingController _voice;
  final _key = TextEditingController();
  final _code = TextEditingController();
  late bool _tls;
  bool _busy = false;
  bool _voiceKeyEdited = false;
  String? _status;
  bool _testingVoiceActivity = false;
  String? _voiceActivityStatus;

  @override
  void initState() {
    super.initState();
    final server = widget.chat.server;
    _host = TextEditingController(text: server.host);
    _grpc = TextEditingController(text: '${server.grpcPort}');
    _http = TextEditingController(text: '${server.httpPort}');
    _voice = TextEditingController(text: server.voice?.toString() ?? '');
    _tls = server.tls;
  }

  @override
  void dispose() {
    for (final controller in [_host, _grpc, _http, _voice, _key, _code]) {
      controller.dispose();
    }
    super.dispose();
  }

  Uri? _voiceUri(String value) {
    final uri = Uri.tryParse(value.trim());
    return uri != null &&
            (uri.scheme == 'ws' || uri.scheme == 'wss') &&
            uri.host.isNotEmpty &&
            uri.userInfo.isEmpty &&
            !uri.hasQuery &&
            !uri.hasFragment
        ? uri
        : null;
  }

  String? _validatePort(String? value) {
    final port = int.tryParse(value ?? '');
    return port == null || port < 1 || port > 65535
        ? 'Informe uma porta válida'
        : null;
  }

  ServerConfig? _candidate() {
    if (_form.currentState?.validate() != true) return null;
    final host = _host.text.trim();
    return ServerConfig(
      host: host.startsWith('[') && host.endsWith(']')
          ? host.substring(1, host.length - 1)
          : host,
      httpPort: int.parse(_http.text),
      grpcPort: int.parse(_grpc.text),
      tls: _tls,
      voice: _voiceUri(_voice.text),
    );
  }

  Future<void> _run(Future<void> Function() operation, String success) async {
    if (_busy) return;
    setState(() {
      _busy = true;
      _status = null;
    });
    try {
      await operation();
      if (mounted) setState(() => _status = success);
    } catch (e) {
      if (mounted) setState(() => _status = plainError(e));
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  void _save() {
    final server = _candidate();
    if (server == null) return;
    _run(() async {
      final key = _key.text.trim();
      if (server.voice != null && _voiceKeyEdited) {
        await widget.chat.auth.saveVoiceKey(server.voice!, key);
      }
      await widget.chat.saveServer(server);
      if (mounted) {
        _key.clear();
        _voiceKeyEdited = false;
      }
    }, 'Configurações salvas.');
  }

  Future<void> _testVoiceActivity() async {
    setState(() {
      _testingVoiceActivity = true;
      _voiceActivityStatus = 'Fale quando a atividade aparecer.';
    });
    try {
      final reply = await _voiceActivity.invokeMethod<String>(
        'testVoiceActivity',
      );
      if (mounted) setState(() => _voiceActivityStatus = reply);
    } on PlatformException catch (error) {
      if (mounted) setState(() => _voiceActivityStatus = error.message);
    } finally {
      if (mounted) setState(() => _testingVoiceActivity = false);
    }
  }

  @override
  Widget build(BuildContext context) {
    final chat = widget.chat;
    final account = chat.account;
    final blocked = _busy || chat.connecting || chat.sending;
    return Form(
      key: _form,
      child: ListView(
        padding: EdgeInsets.fromLTRB(24, 30 + widget.topInset, 24, 28),
        children: [
          const Text(
            'Configurações',
            style: TextStyle(
              fontSize: 34,
              fontWeight: FontWeight.w700,
              letterSpacing: -1.1,
            ),
          ),
          const SizedBox(height: 10),
          const Text(
            'Servidor Neo-Core',
            style: TextStyle(fontSize: 16, fontWeight: FontWeight.w600),
          ),
          const SizedBox(height: 12),
          _field(
            _host,
            'Host / IP',
            hint: 'neo.exemplo.local',
            enabled: !blocked,
            validator: (value) {
              final text = value?.trim() ?? '';
              if (text.isEmpty ||
                  RegExp(r'[\s/?#@]').hasMatch(text) ||
                  (text.contains(':') &&
                      !RegExp(r'^\[?[0-9a-fA-F:]+\]?$').hasMatch(text))) {
                return 'Informe o host sem protocolo ou caminho';
              }
              try {
                final parsed = Uri(scheme: 'https', host: text);
                if (parsed.host.isEmpty) return 'Informe um host válido';
              } on FormatException {
                return 'Informe um host válido';
              }
              return null;
            },
          ),
          _field(
            _grpc,
            'Porta gRPC',
            enabled: !blocked,
            digits: true,
            validator: _validatePort,
          ),
          _field(
            _http,
            'Porta HTTP',
            enabled: !blocked,
            digits: true,
            validator: _validatePort,
          ),
          SwitchListTile(
            contentPadding: EdgeInsets.zero,
            title: const Text('Usar TLS'),
            value: _tls,
            onChanged: blocked ? null : (value) => setState(() => _tls = value),
          ),
          Row(
            children: [
              Expanded(
                child: NeoAction(
                  'Testar conexão',
                  blocked
                      ? null
                      : () {
                          final candidate = _candidate();
                          if (candidate != null) {
                            _run(
                              () => chat.test(candidate),
                              'HTTP e gRPC responderam.',
                            );
                          }
                        },
                ),
              ),
              const SizedBox(width: 9),
              Expanded(
                child: NeoAction(
                  'Salvar',
                  blocked ? null : _save,
                  primary: true,
                ),
              ),
            ],
          ),
          if (_status != null) ...[
            const SizedBox(height: 10),
            Text(_status!, style: const TextStyle(color: NeoColors.muted)),
          ],
          const SizedBox(height: 24),
          Text('Conta Neo', style: Theme.of(context).textTheme.titleLarge),
          const SizedBox(height: 8),
          if (account != null && chat.connectionError == null) ...[
            SheetOption(
              asset: Art.lock,
              title: account.name,
              subtitle: 'Aparelho pareado',
            ),
            if (chat.directoryError != null) Text(chat.directoryError!),
            NeoAction(
              'Desparear este aparelho',
              blocked
                  ? null
                  : () async {
                      final accepted = await showDialog<bool>(
                        context: context,
                        builder: (context) => AlertDialog(
                          title: const Text('Desparear este aparelho?'),
                          actions: [
                            TextButton(
                              onPressed: () => Navigator.pop(context, false),
                              child: const Text('Cancelar'),
                            ),
                            TextButton(
                              onPressed: () => Navigator.pop(context, true),
                              child: const Text('Desparear'),
                            ),
                          ],
                        ),
                      );
                      if (accepted == true && mounted) {
                        _run(chat.unpair, 'Aparelho despareado.');
                      }
                    },
            ),
          ] else ...[
            if (chat.connectionError != null) Text(chat.connectionError!),
            const Text(
              'Salve o endereço do servidor e gere um código de pareamento no painel Neo.',
            ),
            const SizedBox(height: 8),
            _field(
              _code,
              'Código de pareamento',
              digits: true,
              enabled: !blocked && chat.server.configured,
              maxLength: 6,
            ),
            NeoAction(
              'Parear',
              blocked || !chat.server.configured
                  ? null
                  : () {
                      if (!RegExp(r'^\d{6}$').hasMatch(_code.text)) {
                        setState(
                          () => _status = 'Informe os seis dígitos do código.',
                        );
                        return;
                      }
                      _run(() async {
                        await chat.pair(_code.text);
                        if (mounted) _code.clear();
                      }, 'Aparelho pareado.');
                    },
            ),
          ],
          const SizedBox(height: 24),
          Text('Neo Voice', style: Theme.of(context).textTheme.titleLarge),
          const SizedBox(height: 12),
          _field(
            _voice,
            'Endereço WebSocket',
            hint: 'ws://neo.exemplo.local:5002',
            enabled: !blocked,
            validator: (value) {
              if ((value ?? '').trim().isEmpty || _voiceUri(value!) != null) {
                return null;
              }
              return 'Informe um endereço ws:// ou wss://';
            },
          ),
          _field(
            _key,
            'Chave de voz (opcional)',
            secret: true,
            enabled: !blocked,
            onChanged: (_) => _voiceKeyEdited = true,
          ),
          NeoAction('Salvar', blocked ? null : _save, primary: true),
          if (defaultTargetPlatform == TargetPlatform.iOS) ...[
            const SizedBox(height: 24),
            Text(
              'Dynamic Island',
              style: Theme.of(context).textTheme.titleLarge,
            ),
            const SizedBox(height: 8),
            const Text(
              'Faça um teste para permitir o microfone e o reconhecimento de fala. '
              'Depois, em Ajustes → Botão de Ação → Atalho, escolha “Falar com o Neo”.',
            ),
            const SizedBox(height: 8),
            NeoAction(
              'Testar voz na Dynamic Island',
              _testingVoiceActivity ? null : _testVoiceActivity,
            ),
            if (_voiceActivityStatus case final status?) ...[
              const SizedBox(height: 8),
              Text(status, style: const TextStyle(color: NeoColors.muted)),
            ],
          ],
        ],
      ),
    );
  }

  Widget _field(
    TextEditingController controller,
    String label, {
    String? hint,
    String? Function(String?)? validator,
    ValueChanged<String>? onChanged,
    bool enabled = true,
    bool digits = false,
    bool secret = false,
    int? maxLength,
  }) => Padding(
    padding: const EdgeInsets.only(bottom: 14),
    child: TextFormField(
      controller: controller,
      enabled: enabled,
      obscureText: secret,
      autocorrect: false,
      keyboardType: digits ? TextInputType.number : TextInputType.url,
      inputFormatters: digits
          ? [
              FilteringTextInputFormatter.digitsOnly,
              if (maxLength != null)
                LengthLimitingTextInputFormatter(maxLength),
            ]
          : null,
      validator: validator,
      onChanged: onChanged,
      decoration: InputDecoration(
        labelText: label,
        hintText: hint,
        filled: true,
        fillColor: NeoColors.panel,
        labelStyle: const TextStyle(color: NeoColors.muted),
        prefixIcon: const Center(widthFactor: 1, child: NeoArt(Art.server)),
        border: OutlineInputBorder(
          borderRadius: BorderRadius.circular(17),
          borderSide: const BorderSide(color: NeoColors.line),
        ),
        enabledBorder: OutlineInputBorder(
          borderRadius: BorderRadius.circular(17),
          borderSide: const BorderSide(color: NeoColors.line),
        ),
      ),
    ),
  );
}
