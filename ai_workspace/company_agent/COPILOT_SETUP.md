# Microsoft 365 Copilot の設定

アプリでは、StreamlitのサイドバーからGeminiまたはMicrosoft 365 Copilot Chat APIを選択できます。
Copilot連携にはMicrosoft Graphの`/beta` Chat APIを使用します。このAPIは現在プレビュー版であり、
Microsoftは本番環境での利用をサポートしていません。

## Entraアプリの登録

1. Microsoft Entra IDでシングルテナントのWebアプリを登録します。
2. アプリのリダイレクトURIを追加します。ローカル開発時の既定値は
   `http://localhost:8599`です。ホスティング環境では、公開HTTPS URLを使用してください。
3. クライアントシークレットを作成し、ソース管理に含めないでください。
4. 次の**Microsoft Graphの委任されたアクセス許可**を追加し、テナントで必要な同意を付与します。
   `Sites.Read.All`, `Mail.Read`, `People.Read.All`,
   `OnlineMeetingTranscript.Read.All`, `Chat.Read`,
   `ChannelMessage.Read.All`および`ExternalItem.Read.All`。
5. APIを利用する各ユーザーにMicrosoft 365 Copilotライセンスがあることを確認してください。

Chat APIはアプリケーションのアクセス許可をサポートしていません。アプリはOAuth 2.0の
Authorization CodeフローとPKCEを使ってユーザーごとにサインインします。クライアントシークレットは、
認証コードの引き換えとトークンの更新に使用します。アプリのみの認証
（Client Credentialsフロー）は利用できません。

## ローカル環境の設定

`company_agent/.env`に次の値を設定します。

```dotenv
COPILOT_TENANT_ID=
COPILOT_CLIENT_ID=
COPILOT_CLIENT_SECRET=
COPILOT_REDIRECT_URI=http://localhost:8599
```

ホスティング環境では、`COPILOT_REDIRECT_URI`に登録済みのHTTPSリダイレクトURIを正確に設定してください。
`.env`をコミットしたり、クライアントシークレットを共有したりしないでください。

サイドバーで**Microsoft 365 Copilot**を選び、Microsoftのサインインリンクからサインインしてください。
トークンは現在のStreamlitセッション内に保持され、チャット履歴には保存されません。
Copilot Chat APIのリクエストはテキストのみ対応です。アップロードしたファイルの処理やアプリの
ローカルナレッジツールを使う場合は、Geminiに切り替えてください。

## Microsoft Work IQ

Work IQを使う場合は、サイドバーで**Microsoft Work IQ**を選択します。
Microsoft Work IQ CLIを通じて質問し、このアプリのCopilot用`.env`設定とは別にWork IQへサインインします。

1. Node.js 18以降をインストールし、CLIをインストールします。

   ```powershell
   npm install -g @microsoft/workiq
   ```

2. [Work IQのテナント有効化手順](https://learn.microsoft.com/microsoft-365/copilot/extensibility/work-iq/enable-work-iq)に沿って、
   管理者がテナント設定とCopilot Creditsの従量課金を有効にします。
3. ターミナルで`workiq ask -q "What meetings do I have tomorrow?"`を実行し、初回サインインと同意を完了します。
   必要な管理者同意がない場合は、テナント管理者に依頼してください。

このアプリからWork IQへ送信する質問はテキストのみです。ローカル添付ファイルは利用できません。
