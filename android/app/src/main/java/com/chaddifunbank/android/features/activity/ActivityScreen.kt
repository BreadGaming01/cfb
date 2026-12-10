package com.chaddifunbank.android.features.activity

import androidx.compose.foundation.layout.Arrangement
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
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.outlined.PictureAsPdf
import androidx.compose.material.icons.outlined.Search
import androidx.compose.material3.FilterChip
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
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.setValue
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.unit.dp
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import com.chaddifunbank.android.core.AppViewModel
import com.chaddifunbank.android.core.DocumentActions
import com.chaddifunbank.android.core.TransactionDto
import com.chaddifunbank.android.ui.components.CfbTextField
import com.chaddifunbank.android.ui.components.CfbTopBar
import com.chaddifunbank.android.ui.components.EmptyPane
import com.chaddifunbank.android.ui.components.ErrorBanner
import com.chaddifunbank.android.ui.components.ErrorPane
import com.chaddifunbank.android.ui.components.LoadingPane
import com.chaddifunbank.android.ui.components.TransactionRow
import kotlinx.coroutines.launch

@Composable
fun ActivityScreen(viewModel: AppViewModel, onBack: () -> Unit) {
    val session = viewModel.state.collectAsStateWithLifecycle().value
    val context = LocalContext.current
    val scope = rememberCoroutineScope()
    var filter by remember { mutableStateOf<String?>(null) }
    var query by remember { mutableStateOf("") }
    var refresh by remember { mutableIntStateOf(0) }
    var items by remember { mutableStateOf<List<TransactionDto>>(emptyList()) }
    var loading by remember { mutableStateOf(true) }
    var loadingMore by remember { mutableStateOf(false) }
    var page by remember { mutableIntStateOf(1) }
    var hasMore by remember { mutableStateOf(false) }
    var error by remember { mutableStateOf<String?>(null) }
    var downloading by remember { mutableStateOf(false) }

    LaunchedEffect(filter, refresh, session.user?.id) {
        if (session.user == null) return@LaunchedEffect
        loading = true
        error = null
        page = 1
        runCatching { viewModel.repository.transactions(1, filter, query.ifBlank { null }) }
            .onSuccess { (list, meta) ->
                items = list
                hasMore = meta?.hasMore == true
            }
            .onFailure { error = it.message }
        loading = false
    }

    Column(Modifier.fillMaxSize()) {
        CfbTopBar("Activity", onBack = onBack, actions = {
            IconButton(onClick = {
                scope.launch {
                    downloading = true
                    runCatching { viewModel.repository.downloadPassbook() }
                        .onSuccess { DocumentActions.openPdf(context, it) }
                        .onFailure { error = it.message }
                    downloading = false
                }
            }) {
                Icon(Icons.Outlined.PictureAsPdf, contentDescription = "Download passbook")
            }
        })
        Column(Modifier.fillMaxWidth().padding(horizontal = 16.dp)) {
            Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                FilterChip(selected = filter == null, onClick = { filter = null },
                    label = { Text("All") })
                FilterChip(selected = filter == "credit", onClick = { filter = "credit" },
                    label = { Text("Money in") })
                FilterChip(selected = filter == "debit", onClick = { filter = "debit" },
                    label = { Text("Money out") })
            }
            Spacer(Modifier.height(8.dp))
            Row(verticalAlignment = androidx.compose.ui.Alignment.CenterVertically) {
                CfbTextField(
                    value = query,
                    onValueChange = { query = it },
                    label = "Search description",
                    modifier = Modifier.weight(1f),
                    leadingIcon = Icons.Outlined.Search,
                )
                TextButton(onClick = { refresh++ }) { Text("Find") }
            }
            Spacer(Modifier.height(4.dp))
        }
        when {
            loading -> LoadingPane()
            error != null && items.isEmpty() -> ErrorPane(error!!) { refresh++ }
            items.isEmpty() -> EmptyPane("No transactions found",
                "Try another filter or make a transfer.")
            else -> LazyColumn(
                Modifier.fillMaxSize(),
                contentPadding = androidx.compose.foundation.layout.PaddingValues(
                    start = 16.dp, end = 16.dp, bottom = 24.dp
                ),
            ) {
                items(items, key = { it.id }) { tx -> TransactionRow(tx) }
                item {
                    if (hasMore) {
                        TextButton(
                            onClick = {
                                scope.launch {
                                    loadingMore = true
                                    runCatching {
                                        viewModel.repository.transactions(
                                            page + 1, filter, query.ifBlank { null }
                                        )
                                    }.onSuccess { (list, meta) ->
                                        items = items + list
                                        page += 1
                                        hasMore = meta?.hasMore == true
                                    }.onFailure { error = it.message }
                                    loadingMore = false
                                }
                            },
                            modifier = Modifier.fillMaxWidth(),
                        ) { Text(if (loadingMore) "Loading..." else "Load more") }
                    }
                }
                if (error != null) {
                    item { ErrorBanner(error!!, onDismiss = { error = null }) }
                }
            }
        }
    }
}
