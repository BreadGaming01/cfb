package com.chaddifunbank.android.features.platform

import androidx.compose.foundation.layout.*
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.unit.dp
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import com.chaddifunbank.android.core.*
import com.chaddifunbank.android.ui.components.*
import com.chaddifunbank.android.ui.theme.CfbGold
import com.chaddifunbank.android.ui.theme.CfbMint
import kotlinx.coroutines.launch

@Composable
fun IdentityScreen(viewModel: AppViewModel, onBack: () -> Unit) {
    val session = viewModel.state.collectAsStateWithLifecycle().value
    val context = LocalContext.current
    val scope = rememberCoroutineScope()
    var data by remember { mutableStateOf(IdentityDataDto()) }
    var loading by remember { mutableStateOf(true) }
    var error by remember { mutableStateOf<String?>(null) }
    var message by remember { mutableStateOf<String?>(null) }
    var busy by remember { mutableStateOf(false) }

    LaunchedEffect(session.user?.id) {
        if (session.user == null) return@LaunchedEffect
        loading = true
        runCatching { data = viewModel.repository.identity() }.onFailure { error = it.message }
        loading = false
    }

    Column(Modifier.fillMaxSize()) {
        CfbTopBar("Identity card", onBack = onBack)
        when {
            loading -> LoadingPane(label = "Loading identity card...")
            error != null -> ErrorPane(error!!) { }
            else -> Column(Modifier.fillMaxSize().verticalScroll(rememberScrollState()).padding(horizontal = 16.dp)) {
                message?.let { Text(it, color = CfbMint, modifier = Modifier.padding(vertical = 6.dp)) }
                Card(colors = CardDefaults.cardColors(containerColor = MaterialTheme.colorScheme.surface),
                    shape = RoundedCornerShape(22.dp), modifier = Modifier.fillMaxWidth()) {
                    Column(Modifier.padding(20.dp)) {
                        Text("REPUBLIC OF LANIA · CFB", style = MaterialTheme.typography.labelMedium, color = CfbGold)
                        Text(data.card.fullName.ifBlank { session.user?.fullName ?: "" },
                            style = MaterialTheme.typography.headlineSmall)
                        Text(data.card.username, color = MaterialTheme.colorScheme.onSurfaceVariant)
                        Spacer(Modifier.height(10.dp))
                        InfoRow("Card number", data.card.cardNumber)
                        InfoRow("Status", data.card.status)
                        InfoRow("Issued", data.card.issuedAt)
                        InfoRow("Expires", data.card.expiresAt)
                        if (data.card.department.isNotBlank()) InfoRow("Department", data.card.department)
                        if (data.card.designation.isNotBlank()) InfoRow("Designation", data.card.designation)
                        Spacer(Modifier.height(8.dp))
                        Text("Verification", style = MaterialTheme.typography.titleSmall)
                        Text(data.card.verifyUrl ?: "—", style = MaterialTheme.typography.bodySmall)
                    }
                }
                Spacer(Modifier.height(12.dp))
                CfbButton("Refresh card", {
                    scope.launch {
                        busy = true
                        runCatching { data = viewModel.repository.refreshIdentity() }
                            .onSuccess { message = "Identity card refreshed" }
                            .onFailure { error = it.message }
                        busy = false
                    }
                }, loading = busy)
                Spacer(Modifier.height(8.dp))
                CfbButton("Download PDF", {
                    scope.launch {
                        busy = true
                        runCatching { viewModel.repository.downloadIdentityPdf() }
                            .onSuccess { DocumentActions.openPdf(context, it) }
                            .onFailure { error = it.message }
                        busy = false
                    }
                }, loading = busy)
                Spacer(Modifier.height(20.dp))
            }
        }
    }
}
