import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:neo_mobile/app.dart';
import 'package:neo_mobile/config/app_config.dart';
import 'package:neo_mobile/models/chat_message.dart';
import 'package:neo_mobile/providers/chat_provider.dart';
import 'package:neo_mobile/services/auth_service.dart';
import 'package:shared_preferences/shared_preferences.dart';

void main() {
  TestWidgetsFlutterBinding.ensureInitialized();

  testWidgets('abre a configuração no primeiro uso e o painel de privacidade', (
    tester,
  ) async {
    SharedPreferences.setMockInitialValues({});
    final prefs = await SharedPreferences.getInstance();
    final chat = ChatProvider(AppConfig(prefs), AuthService(prefs));
    await tester.binding.setSurfaceSize(const Size(393, 852));
    addTearDown(() => tester.binding.setSurfaceSize(null));

    await tester.pumpWidget(NeoApp(chat: chat));
    await tester.pumpAndSettle();

    await tester.tap(find.text('Abrir configurações'));
    await tester.pumpAndSettle();
    expect(find.text('Servidor Neo-Core'), findsOneWidget);
    expect(find.text('Porta gRPC'), findsOneWidget);

    await tester.tap(find.byTooltip('Privacidade'));
    await tester.pumpAndSettle();
    expect(find.text('Modo privado'), findsOneWidget);
    expect(find.text('Indisponível'), findsOneWidget);
    expect(find.text('Ocultar a tela ao sair'), findsOneWidget);
    await tester.tap(find.text('Concluir'));
    await tester.pumpAndSettle();
    expect(find.text('Servidor Neo-Core'), findsOneWidget);
  });

  testWidgets('compositor abre modelos e anexos, e menu mostra o canal', (
    tester,
  ) async {
    SharedPreferences.setMockInitialValues({});
    final prefs = await SharedPreferences.getInstance();
    final chat = _ConnectedChat(prefs);
    chat.models = [
      const ModelChoice('neo', 'model-id', 'Modelo de teste', 'Descrição'),
    ];
    chat.channels = [
      {'slug': 'geral', 'name': 'Geral'},
    ];
    chat.messages = const [
      ChatMessage('user', 'Posso organizar a semana?'),
      ChatMessage('assistant', 'Posso ajudar com isso.'),
    ];
    await tester.binding.setSurfaceSize(const Size(393, 852));
    addTearDown(() => tester.binding.setSurfaceSize(null));

    await tester.pumpWidget(NeoApp(chat: chat));
    await tester.pumpAndSettle();
    expect(find.text('Posso organizar a semana?'), findsOneWidget);

    await tester.tap(find.text('Mensagem…'));
    await tester.pumpAndSettle();
    await tester.tap(find.text('Modelo'));
    await tester.pumpAndSettle();
    expect(find.text('Selecionar modelo'), findsOneWidget);
    await tester.tap(find.text('Modelo de teste'));
    await tester.pumpAndSettle();
    expect(chat.model?.id, 'model-id');

    await tester.tap(find.byTooltip('Adicionar anexos'));
    await tester.pumpAndSettle();
    expect(find.text('Fotos'), findsOneWidget);
    expect(find.text('Arquivos'), findsOneWidget);
    expect(find.text('Câmera'), findsOneWidget);
    await tester.tap(find.byTooltip('Fechar'));
    await tester.pumpAndSettle();

    await tester.tap(find.byTooltip('Abrir menu'));
    await tester.pumpAndSettle();
    expect(find.text('Nova conversa'), findsOneWidget);
    expect(find.text('Geral'), findsOneWidget);
    expect(tester.takeException(), isNull);
  });

  testWidgets(
    'mensagens rolam sob a barra de status e os botões ficam abaixo',
    (tester) async {
      const statusBarHeight = 62.0;
      tester.view.padding = FakeViewPadding(
        top: statusBarHeight * tester.view.devicePixelRatio,
      );
      addTearDown(tester.view.resetPadding);
      await tester.binding.setSurfaceSize(const Size(393, 852));
      addTearDown(() => tester.binding.setSurfaceSize(null));

      SharedPreferences.setMockInitialValues({});
      final prefs = await SharedPreferences.getInstance();
      final chat = _ConnectedChat(prefs)
        ..messages = List.generate(
          30,
          (index) => ChatMessage('user', 'Item $index'),
        );

      await tester.pumpWidget(NeoApp(chat: chat));
      await tester.pumpAndSettle();
      final messages = tester.widget<ListView>(
        find.byWidgetPredicate(
          (widget) => widget is ListView && widget.controller != null,
        ),
      );
      messages.controller!.jumpTo(0);
      await tester.pumpAndSettle();

      final firstMessage = find.text('Item 0');
      final menu = find.byTooltip('Abrir menu');
      expect(tester.getTopLeft(menu).dy, greaterThan(statusBarHeight));
      expect(tester.getTopLeft(firstMessage).dy, greaterThan(statusBarHeight));

      await tester.dragFrom(const Offset(190, 45), const Offset(0, -120));
      await tester.pumpAndSettle();

      expect(
        tester.getTopLeft(firstMessage).dy,
        inExclusiveRange(0, statusBarHeight),
      );
      expect(tester.getTopLeft(menu).dy, greaterThan(statusBarHeight));
    },
  );
}

class _ConnectedChat extends ChatProvider {
  _ConnectedChat(SharedPreferences prefs)
    : super(AppConfig(prefs), AuthService(prefs));

  @override
  bool get ready => true;
}
