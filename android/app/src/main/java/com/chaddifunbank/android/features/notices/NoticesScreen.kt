package com.chaddifunbank.android.features.notices

import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material3.Card
import androidx.compose.material3.CardDefaults
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.setValue
import androidx.compose.ui.Modifier
import androidx.compose.ui.unit.dp
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import com.chaddifunbank.android.core.AppViewModel
import com.chaddifunbank.android.core.NoticeDto
import com.chaddifunbank.android.core.formatDate
import com.chaddifunbank.android.ui.components.CfbTopBar
import com.chaddifunbank.android.ui.components.EmptyPane
import com.chaddifunbank.android.ui.components.ErrorBanner
import com.chaddifunbank.android.ui.components.ErrorPane
import com.chaddifunbank.android.ui.components.LoadingPane
import com.chaddifunbank.android.ui.components.StatusPill
import kotlinx.coroutines.launch

@Composable
fun NoticesScreen(viewModel: AppViewModel, onBack: () -> Unit) {
    val session = viewModel.state.collectAsStateWithLifecycle().value
    val scope = rememberCoroutineScope()
    var items by remember { mutableStateOf<List<NoticeDto>>(emptyList()) }
    var loading by remember { mutableStateOf(true) }
    var error by remember { mutableStateOf<String?>(null) }
    var refresh by remember { mutableStateOf(0) }

    LaunchedEffect(refresh, session.user?.id) {
        if (session.user == null) return@LaunchedEffect
        loading = true
        runCatching { viewModel.repository.notices() }
            .onSuccess { items = it }
            .onFailure { error = it.message }
        loading = false
    }

    Column(Modifier.fillMaxSize()) {
        CfbTopBar("Notices", onBack = onBack)
        when {
            loading -> LoadingPane()
            error != null && items.isEmpty() -> ErrorPane(error!!) { refresh++ }
            items.isEmpty() -> EmptyPane("No notices", "Bank messages will appear here.")
            else -> LazyColumn(
                Modifier.fillMaxSize(),
                contentPadding = androidx.compose.foundation.layout.PaddingValues(16.dp),
            ) {
                items(items, key = { it.id }) { notice ->
                    Card(
                        colors = CardDefaults.cardColors(
                            containerColor = if (notice.isRead)
                                MaterialTheme.colorScheme.surface
                            else MaterialTheme.colorScheme.primaryContainer.copy(alpha = 0.35f)
                        ),
                        shape = RoundedCornerShape(16.dp),
                        modifier = Modifier.fillMaxWidth().padding(vertical = 4.dp),
                    ) {
                        Column(Modifier.padding(14.dp)) {
                            Row(Modifier.fillMaxWidth(), horizontalArrangement = androidx.compose.foundation.layout.Arrangement.SpaceBetween) {
                                Text(notice.title, style = MaterialTheme.typography.titleMedium)
                                if (!notice.isRead) StatusPill("new")
                            }
                            Spacer(Modifier.height(4.dp))
                            Text(notice.content, style = MaterialTheme.typography.bodyMedium)
                            Spacer(Modifier.height(6.dp))
                            Row(Modifier.fillMaxWidth(), horizontalArrangement = androidx.compose.foundation.layout.Arrangement.SpaceBetween) {
                                Text(formatDate(notice.createdAtIst ?: notice.createdAt),
                                    color = MaterialTheme.colorScheme.onSurfaceVariant,
                                    style = MaterialTheme.typography.labelSmall)
                                if (!notice.isRead) {
                                    TextButton(onClick = {
                                        scope.launch {
                                            runCatching { viewModel.repository.markNoticeRead(notice.id) }
                                                .onSuccess { refresh++ }
                                                .onFailure { error = it.message }
                                        }
                                    }) { Text("Mark read") }
                                }
                            }
                        }
                    }
                }
                item {
                    error?.let { ErrorBanner(it, onDismiss = { error = null }) }
                }
            }
        }
    }
}
