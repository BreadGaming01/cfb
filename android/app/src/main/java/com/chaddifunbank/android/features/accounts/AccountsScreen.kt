package com.chaddifunbank.android.features.accounts

import android.content.ClipData
import android.content.ClipboardManager
import android.content.Context
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.verticalScroll
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.outlined.ContentCopy
import androidx.compose.material.icons.outlined.PictureAsPdf
import androidx.compose.material3.Card
import androidx.compose.material3.CardDefaults
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.unit.dp
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import com.chaddifunbank.android.core.AccountDto
import com.chaddifunbank.android.core.AppViewModel
import com.chaddifunbank.android.core.DocumentActions
import com.chaddifunbank.android.core.formatDate
import com.chaddifunbank.android.core.formatMoney
import com.chaddifunbank.android.ui.components.CfbButton
import com.chaddifunbank.android.ui.components.CfbTopBar
import com.chaddifunbank.android.ui.components.ErrorBanner
import com.chaddifunbank.android.ui.components.ErrorPane
import com.chaddifunbank.android.ui.components.InfoRow
import com.chaddifunbank.android.ui.components.LoadingPane
import com.chaddifunbank.android.ui.theme.CfbMint
import kotlinx.coroutines.launch

@Composable
fun AccountsScreen(viewModel: AppViewModel, onBack: () -> Unit) {
    val session = viewModel.state.collectAsStateWithLifecycle().value
    val context = LocalContext.current
    val scope = rememberCoroutineScope()
    var accounts by remember { mutableStateOf<List<AccountDto>>(emptyList()) }
    var error by remember { mutableStateOf<String?>(null) }
    var loading by remember { mutableStateOf(true) }
    var downloading by remember { mutableStateOf(false) }
    var refreshKey by remember { mutableStateOf(0) }

    LaunchedEffect(session.user?.id, refreshKey) {
        loading = true
        runCatching { viewModel.repository.accounts() }
            .onSuccess { accounts = it }
            .onFailure { error = it.message }
        loading = false
    }

    Column(Modifier.fillMaxSize()) {
        CfbTopBar("Your accounts", onBack = onBack)
        when {
            loading -> LoadingPane()
            error != null && accounts.isEmpty() -> ErrorPane(error!!) { refreshKey++ }
            else -> Column(
                Modifier.fillMaxSize().verticalScroll(rememberScrollState())
                    .padding(horizontal = 16.dp),
            ) {
                accounts.forEach { account ->
                    Card(
                        shape = RoundedCornerShape(22.dp),
                        colors = CardDefaults.cardColors(
                            containerColor = MaterialTheme.colorScheme.surface
                        ),
                        modifier = Modifier.fillMaxWidth().padding(bottom = 12.dp),
                    ) {
                        Column(Modifier.padding(18.dp)) {
                            Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.SpaceBetween) {
                                Column {
                                    Text(account.accountType.replaceFirstChar { it.uppercase() } + " account",
                                        style = MaterialTheme.typography.titleMedium)
                                    Text(account.accountCategory,
                                        color = MaterialTheme.colorScheme.onSurfaceVariant,
                                        style = MaterialTheme.typography.bodySmall)
                                }
                                Text(formatMoney(account.balance),
                                    color = CfbMint,
                                    style = MaterialTheme.typography.titleLarge)
                            }
                            Spacer(Modifier.height(12.dp))
                            InfoRow("Account number", account.accountNumber)
                            InfoRow("CIF number", account.cifNumber)
                            InfoRow("IFSC", account.ifscCode)
                            InfoRow("Status", account.status)
                            InfoRow("Opened", formatDate(account.createdAt))
                            Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                                IconButton(onClick = { copy(context, account.accountNumber) }) {
                                    Icon(Icons.Outlined.ContentCopy, contentDescription = "Copy account number")
                                }
                                IconButton(onClick = { copy(context, account.cifNumber) }) {
                                    Icon(Icons.Outlined.ContentCopy, contentDescription = "Copy CIF")
                                }
                            }
                        }
                    }
                }
                CfbButton(
                    text = if (downloading) "Preparing passbook..." else "Download passbook PDF",
                    onClick = {
                        scope.launch {
                            downloading = true
                            runCatching { viewModel.repository.downloadPassbook() }
                                .onSuccess { DocumentActions.openPdf(context, it) }
                                .onFailure { error = it.message }
                            downloading = false
                        }
                    },
                    loading = downloading,
                )
                Spacer(Modifier.height(12.dp))
                Text(
                    "Passbook includes every credit and debit with running balances, " +
                        "generated by the bank server.",
                    color = MaterialTheme.colorScheme.onSurfaceVariant,
                    style = MaterialTheme.typography.labelSmall,
                )
                Spacer(Modifier.height(24.dp))
                error?.let { ErrorBanner(it, onDismiss = { error = null }) }
            }
        }
    }
}

private fun copy(context: Context, value: String) {
    val manager = context.getSystemService(Context.CLIPBOARD_SERVICE) as ClipboardManager
    manager.setPrimaryClip(ClipData.newPlainText("CFB", value))
}
