package com.chaddifunbank.android.features.dashboard

import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.outlined.AdminPanelSettings
import androidx.compose.material.icons.outlined.CreditCard
import androidx.compose.material.icons.outlined.Notifications
import androidx.compose.material.icons.outlined.QrCodeScanner
import androidx.compose.material.icons.outlined.ReceiptLong
import androidx.compose.material.icons.outlined.SwapHoriz
import androidx.compose.material3.Card
import androidx.compose.material3.CardDefaults
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableIntStateOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.vector.ImageVector
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import com.chaddifunbank.android.core.AppViewModel
import com.chaddifunbank.android.core.DashboardData
import com.chaddifunbank.android.core.formatMoney
import com.chaddifunbank.android.ui.components.BalanceHero
import com.chaddifunbank.android.ui.components.CfbTopBar
import com.chaddifunbank.android.ui.components.EmptyPane
import com.chaddifunbank.android.ui.components.ErrorBanner
import com.chaddifunbank.android.ui.components.ErrorPane
import com.chaddifunbank.android.ui.components.LoadingPane
import com.chaddifunbank.android.ui.components.SectionTitle
import com.chaddifunbank.android.ui.components.TransactionRow
import com.chaddifunbank.android.ui.theme.CfbCyan
import com.chaddifunbank.android.ui.theme.CfbGold
import com.chaddifunbank.android.ui.theme.CfbMint

@Composable
fun DashboardScreen(
    viewModel: AppViewModel,
    onOpenCards: () -> Unit,
    onOpenPay: () -> Unit,
    onOpenScan: () -> Unit,
    onOpenActivity: () -> Unit,
    onOpenNotices: () -> Unit,
    onOpenAdmin: () -> Unit,
) {
    val session = viewModel.state.collectAsStateWithLifecycle().value
    var data by remember { mutableStateOf<DashboardData?>(null) }
    var error by remember { mutableStateOf<String?>(null) }
    var loading by remember { mutableStateOf(true) }
    var refreshKey by remember { mutableIntStateOf(0) }

    LaunchedEffect(refreshKey, session.user?.id) {
        if (session.user == null) return@LaunchedEffect
        loading = true
        error = null
        runCatching { viewModel.repository.dashboard() }
            .onSuccess { data = it }
            .onFailure { error = it.message ?: "Could not load your dashboard" }
        loading = false
    }

    Column(Modifier.fillMaxSize()) {
        CfbTopBar(
            title = "Chaddi Fun Bank",
            actions = {
                IconButton(onClick = onOpenNotices) {
                    androidx.compose.material3.BadgedBox(
                        badge = {
                            val unread = data?.unreadNotices ?: 0
                            if (unread > 0) {
                                androidx.compose.material3.Badge { Text("$unread") }
                            }
                        }
                    ) {
                        Icon(Icons.Outlined.Notifications, contentDescription = "Notices")
                    }
                }
                if (session.user?.isAdmin == true) {
                    IconButton(onClick = onOpenAdmin) {
                        Icon(Icons.Outlined.AdminPanelSettings, contentDescription = "Admin")
                    }
                }
            },
        )
        when {
            loading && data == null -> LoadingPane()
            error != null && data == null -> ErrorPane(error!!) { refreshKey++ }
            data == null -> EmptyPane("No dashboard data")
            else -> {
                val dashboard = data!!
                LazyColumn(
                    Modifier.fillMaxSize(),
                    contentPadding = androidx.compose.foundation.layout.PaddingValues(
                        start = 16.dp, end = 16.dp, bottom = 24.dp
                    ),
                    verticalArrangement = Arrangement.spacedBy(10.dp),
                ) {
                    item {
                        Text(
                            "Hello, ${dashboard.user.username}",
                            style = MaterialTheme.typography.headlineMedium,
                            modifier = Modifier.padding(top = 4.dp),
                        )
                        Text(
                            if (dashboard.user.isFrozen) "Your account is frozen. Contact the bank."
                            else "Republic of Lania · BRAD",
                            color = if (dashboard.user.isFrozen) MaterialTheme.colorScheme.error
                            else MaterialTheme.colorScheme.onSurfaceVariant,
                        )
                        Spacer(Modifier.height(8.dp))
                        BalanceHero(
                            name = dashboard.user.fullName.ifBlank { dashboard.user.username },
                            accountNumber = dashboard.account.accountNumber,
                            balance = dashboard.account.balance,
                        )
                    }
                    item {
                        Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                            QuickAction("Transfer", Icons.Outlined.SwapHoriz, onOpenPay, Modifier.weight(1f))
                            QuickAction("Scan QR", Icons.Outlined.QrCodeScanner, onOpenScan, Modifier.weight(1f))
                            QuickAction("Cards", Icons.Outlined.CreditCard, onOpenCards, Modifier.weight(1f))
                            QuickAction("Activity", Icons.Outlined.ReceiptLong, onOpenActivity, Modifier.weight(1f))
                        }
                    }
                    item {
                        Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                            StatCard("Money in", formatMoney(dashboard.stats.totalCredit),
                                CfbMint, Modifier.weight(1f))
                            StatCard("Money out", formatMoney(dashboard.stats.totalDebit),
                                CfbGold, Modifier.weight(1f))
                        }
                    }
                    if (dashboard.admin != null) {
                        item {
                            Card(
                                onClick = onOpenAdmin,
                                colors = CardDefaults.cardColors(
                                    containerColor = CfbCyan.copy(alpha = 0.10f)
                                ),
                                shape = RoundedCornerShape(18.dp),
                                modifier = Modifier.fillMaxWidth(),
                            ) {
                                Row(Modifier.padding(16.dp), verticalAlignment = Alignment.CenterVertically) {
                                    Icon(Icons.Outlined.AdminPanelSettings, contentDescription = null,
                                        tint = CfbCyan)
                                    Spacer(Modifier.width(10.dp))
                                    Column(Modifier.weight(1f)) {
                                        Text("Administrator console",
                                            style = MaterialTheme.typography.titleMedium)
                                        Text(
                                            "${dashboard.admin.users} users · " +
                                                "${dashboard.admin.pendingCardRequests} card requests · " +
                                                "${dashboard.admin.pendingLoanApplications} loans",
                                            color = MaterialTheme.colorScheme.onSurfaceVariant,
                                            style = MaterialTheme.typography.bodySmall,
                                        )
                                    }
                                    Text("Open", color = CfbCyan,
                                        style = MaterialTheme.typography.labelLarge)
                                }
                            }
                        }
                    }
                    item {
                        SectionTitle("Recent activity") {
                            TextButton(onClick = onOpenActivity) { Text("See all") }
                        }
                    }
                    if (dashboard.recentTransactions.isEmpty()) {
                        item {
                            Text("No transactions yet. Make your first transfer.",
                                color = MaterialTheme.colorScheme.onSurfaceVariant,
                                modifier = Modifier.padding(vertical = 12.dp))
                        }
                    } else {
                        items(dashboard.recentTransactions, key = { it.id }) { tx ->
                            TransactionRow(tx)
                        }
                    }
                    if (error != null) {
                        item { ErrorBanner(error!!, onDismiss = { error = null }) }
                    }
                }
            }
        }
    }
}

@Composable
private fun QuickAction(
    label: String,
    icon: ImageVector,
    onClick: () -> Unit,
    modifier: Modifier = Modifier,
) {
    Card(
        onClick = onClick,
        modifier = modifier,
        shape = RoundedCornerShape(18.dp),
        colors = CardDefaults.cardColors(containerColor = MaterialTheme.colorScheme.surface),
    ) {
        Column(
            Modifier.fillMaxWidth().padding(vertical = 14.dp),
            horizontalAlignment = Alignment.CenterHorizontally,
        ) {
            Icon(icon, contentDescription = null, tint = CfbCyan, modifier = Modifier.size(26.dp))
            Spacer(Modifier.height(6.dp))
            Text(label, style = MaterialTheme.typography.labelSmall, maxLines = 1)
        }
    }
}

@Composable
private fun StatCard(label: String, value: String, accent: androidx.compose.ui.graphics.Color,
                     modifier: Modifier = Modifier) {
    Card(
        modifier = modifier,
        shape = RoundedCornerShape(16.dp),
        colors = CardDefaults.cardColors(containerColor = MaterialTheme.colorScheme.surface),
    ) {
        Column(Modifier.padding(14.dp)) {
            Text(label, color = MaterialTheme.colorScheme.onSurfaceVariant,
                style = MaterialTheme.typography.labelSmall)
            Spacer(Modifier.height(4.dp))
            Text(value, color = accent, style = MaterialTheme.typography.titleMedium,
                fontWeight = FontWeight.SemiBold, maxLines = 1)
        }
    }
}
