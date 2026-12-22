import 'package:flutter/material.dart';
import 'package:flutter_localizations/flutter_localizations.dart';

import 'config/theme.dart';
import 'providers/chat_provider.dart';
import 'screens/home_screen.dart';

class NeoApp extends StatefulWidget {
  const NeoApp({super.key, required this.chat});
  final ChatProvider chat;

  @override
  State<NeoApp> createState() => _NeoAppState();
}

class _NeoAppState extends State<NeoApp> with WidgetsBindingObserver {
  bool _inactive = false;

  @override
  void initState() {
    super.initState();
    WidgetsBinding.instance.addObserver(this);
  }

  @override
  void didChangeAppLifecycleState(AppLifecycleState state) {
    setState(() => _inactive = state != AppLifecycleState.resumed);
  }

  @override
  void dispose() {
    WidgetsBinding.instance.removeObserver(this);
    super.dispose();
  }

  @override
  Widget build(BuildContext context) => MaterialApp(
    title: 'Neo Mobile',
    theme: NeoTheme.dark,
    debugShowCheckedModeBanner: false,
    locale: const Locale('pt', 'BR'),
    supportedLocales: const [Locale('pt', 'BR')],
    localizationsDelegates: GlobalMaterialLocalizations.delegates,
    home: HomeScreen(chat: widget.chat),
    builder: (context, content) => Stack(
      fit: StackFit.expand,
      children: [
        content!,
        if (_inactive && widget.chat.coverOnPause)
          const ColoredBox(color: NeoColors.background),
      ],
    ),
  );
}
