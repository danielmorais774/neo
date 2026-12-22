# Neo Mobile

Cliente Flutter para iOS e Android com a interface **03 · Vidro iOS escuro** do Figma. O app usa o mesmo pareamento por aparelho, protocolo de chat gRPC e APIs de modelos, conversas, canais e arquivos do Neo Desktop.

## Rodar em debug

Use Flutter 3.44 ou superior, iOS 15 ou superior e Android API 24 ou superior.

```bash
cd neo-mobile
flutter pub get
flutter run
```

Em **Configurações**, informe o host do Neo Core que o celular alcança, a porta HTTP e a porta gRPC. O Core usa 8000 para HTTP e 50051 para gRPC por padrão. Ative TLS quando ambos os endpoints estiverem configurados para TLS. Teste a conexão, salve e use o código de seis dígitos gerado no painel Neo para parear o aparelho. O token fica no armazenamento seguro do sistema.

Para usar **Live**, configure também a URL WebSocket do Neo Voice e a chave de voz, quando o serviço exigir. O app envia o áudio do microfone para o Neo Voice e a transcrição final para o chat do Core. Use uma instância do Neo Voice configurada sem encaminhamento automático de turnos ao Core, como no desktop, para que cada fala gere um único turno.

Os valores iniciais podem ser definidos com `--dart-define` usando `NEO_CORE_HOST`, `NEO_CORE_HTTP_PORT`, `NEO_CORE_GRPC_PORT`, `NEO_CORE_TLS` e `NEO_VOICE_WS_URL`. Os valores salvos no app prevalecem.

O painel **Privacidade** mostra as opções de conversa disponíveis. O modo privado e a memória por conversa ainda dependem de suporte do Neo Core. A opção de ocultar a tela atua localmente quando o app perde o foco.

## Falar com o Neo pelo Botão de Ação

No iPhone com Dynamic Island e iOS 18 ou superior, abra **Neo Mobile → Configurações → Dynamic Island → Testar voz na Dynamic Island** e permita o microfone e o reconhecimento de fala. Em **Ajustes do iPhone → Botão de Ação → Atalho**, selecione **Falar com o Neo**. Se o atalho não aparecer na lista, crie um atalho no app **Atalhos** com a ação **Falar com o Neo** do Neo Mobile e selecione esse atalho nos Ajustes.

Segure o Botão de Ação até o atalho começar, solte o botão e fale em português. As barras azuis se movem enquanto o Neo está ouvindo. Faça uma pausa para receber a resposta simulada em texto e em voz alta. O toque simples na Dynamic Island compacta abre o app. Toque e segure para expandir a ilha e acessar o ícone quadrado de interrupção. O teste funciona sem pareamento e sem o Neo Voice.

## Verificar

```bash
flutter analyze
flutter test
```

Os testes de conexão usam servidores HTTP e gRPC locais com o contrato do Core. Para atualizar o código gerado após uma mudança de protocolo, use `protoc` e `protoc_plugin` a partir da raiz do monorepo.

```bash
protoc -I neo-core/proto --dart_out=grpc:neo-mobile/lib/generated neo-core/proto/neo_desktop.proto
```
