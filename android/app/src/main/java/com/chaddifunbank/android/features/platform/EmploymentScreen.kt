package com.chaddifunbank.android.features.platform

import androidx.compose.foundation.layout.*
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.text.input.KeyboardType
import androidx.compose.ui.unit.dp
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import com.chaddifunbank.android.core.*
import com.chaddifunbank.android.ui.components.*
import com.chaddifunbank.android.ui.theme.CfbGold
import com.chaddifunbank.android.ui.theme.CfbMint
import kotlinx.coroutines.launch

@Composable
fun EmploymentScreen(viewModel: AppViewModel, onBack: () -> Unit) {
    val session = viewModel.state.collectAsStateWithLifecycle().value
    val scope = rememberCoroutineScope()
    var jobs by remember { mutableStateOf<List<JobDto>>(emptyList()) }
    var apps by remember { mutableStateOf<List<JobApplicationDto>>(emptyList()) }
    var employment by remember { mutableStateOf(EmploymentDataDto()) }
    var loading by remember { mutableStateOf(true) }
    var error by remember { mutableStateOf<String?>(null) }
    var message by remember { mutableStateOf<String?>(null) }
    var refresh by remember { mutableStateOf(0) }
    var tab by remember { mutableStateOf(0) }
    var applyJob by remember { mutableStateOf<JobDto?>(null) }

    LaunchedEffect(refresh, session.user?.id) {
        if (session.user == null) return@LaunchedEffect
        loading = true; error = null
        runCatching {
            jobs = viewModel.repository.jobs()
            apps = viewModel.repository.applications()
            employment = viewModel.repository.employment()
        }.onFailure { error = it.message }
        loading = false
    }

    Column(Modifier.fillMaxSize()) {
        CfbTopBar("Jobs & payroll", onBack = onBack)
        if (loading) { LoadingPane(label = "Loading employment..."); return@Column }
        if (error != null && jobs.isEmpty() && apps.isEmpty()) { ErrorPane(error!!) { refresh++ }; return@Column }
        Row(Modifier.fillMaxWidth().padding(horizontal = 16.dp), horizontalArrangement = Arrangement.spacedBy(6.dp)) {
            FilterChip(tab == 0, { tab = 0 }, label = { Text("Jobs") })
            FilterChip(tab == 1, { tab = 1 }, label = { Text("Applications") })
            FilterChip(tab == 2, { tab = 2 }, label = { Text("My contracts") })
        }
        Column(Modifier.fillMaxSize().verticalScroll(rememberScrollState()).padding(horizontal = 16.dp)) {
            message?.let { Text(it, color = CfbMint, modifier = Modifier.padding(vertical = 6.dp)) }
            error?.let { ErrorBanner(it, onDismiss = { error = null }); Spacer(Modifier.height(8.dp)) }
            when (tab) {
                0 -> {
                    if (jobs.isEmpty()) EmptyPane("No open jobs")
                    jobs.forEach { job ->
                        Card(colors = CardDefaults.cardColors(containerColor = MaterialTheme.colorScheme.surface),
                            shape = RoundedCornerShape(16.dp), modifier = Modifier.fillMaxWidth().padding(vertical = 5.dp)) {
                            Column(Modifier.padding(14.dp)) {
                                Text(job.title, style = MaterialTheme.typography.titleMedium)
                                Text("${job.company} (${job.symbol})", color = MaterialTheme.colorScheme.onSurfaceVariant)
                                Text(job.description, style = MaterialTheme.typography.bodySmall)
                                Text("${job.positions} positions · ${formatMoney(job.salaryMin)}–${formatMoney(job.salaryMax)}",
                                    color = CfbGold, style = MaterialTheme.typography.labelSmall)
                                TextButton(enabled = job.isActive, onClick = { applyJob = job }) { Text("Apply") }
                            }
                        }
                    }
                }
                1 -> {
                    if (apps.isEmpty()) EmptyPane("No applications yet")
                    apps.forEach { app ->
                        Card(colors = CardDefaults.cardColors(containerColor = MaterialTheme.colorScheme.surface),
                            shape = RoundedCornerShape(16.dp), modifier = Modifier.fillMaxWidth().padding(vertical = 5.dp)) {
                            Row(Modifier.padding(14.dp), horizontalArrangement = Arrangement.SpaceBetween) {
                                Column(Modifier.weight(1f)) {
                                    Text(app.jobTitle, style = MaterialTheme.typography.titleMedium)
                                    Text(app.company, color = MaterialTheme.colorScheme.onSurfaceVariant)
                                    Text(app.position, style = MaterialTheme.typography.bodySmall)
                                }
                                StatusPill(app.status)
                            }
                        }
                    }
                }
                else -> {
                    if (employment.contracts.isEmpty()) EmptyPane("No employment contracts")
                    employment.contracts.forEach { contract ->
                        Card(colors = CardDefaults.cardColors(containerColor = MaterialTheme.colorScheme.surface),
                            shape = RoundedCornerShape(16.dp), modifier = Modifier.fillMaxWidth().padding(vertical = 5.dp)) {
                            Column(Modifier.padding(14.dp)) {
                                Text("${contract.position} · ${contract.company}",
                                    style = MaterialTheme.typography.titleMedium)
                                Text("${formatMoney(contract.salaryAmount)} every ${contract.intervalDays} days",
                                    color = CfbGold)
                                Text("Next ${formatDate(contract.nextPaymentAt)}", style = MaterialTheme.typography.labelSmall)
                                StatusPill(contract.status)
                            }
                        }
                    }
                }
            }
            Spacer(Modifier.height(20.dp))
        }
    }

    applyJob?.let { job ->
        ApplyDialog(job, { applyJob = null }) { position, skills, qualifications, experience, note ->
            scope.launch {
                runCatching {
                    viewModel.repository.applyJob(job.id, position, skills, qualifications, experience, note)
                }.onSuccess { message = "Application submitted"; applyJob = null; refresh++ }
                    .onFailure { error = it.message }
            }
        }
    }
}

@Composable
private fun ApplyDialog(job: JobDto, onDismiss: () -> Unit,
                        onSubmit: (String, String, String, String, String) -> Unit) {
    var position by remember { mutableStateOf(job.title) }
    var skills by remember { mutableStateOf("") }
    var qualifications by remember { mutableStateOf("") }
    var experience by remember { mutableStateOf("") }
    var note by remember { mutableStateOf("") }
    AlertDialog(onDismissRequest = onDismiss, title = { Text("Apply · ${job.title}") }, text = {
        Column(Modifier.verticalScroll(rememberScrollState())) {
            CfbTextField(position, { position = it }, "Position")
            CfbTextField(skills, { skills = it }, "Skills")
            CfbTextField(qualifications, { qualifications = it }, "Qualifications")
            CfbTextField(experience, { experience = it }, "Experience")
            CfbTextField(note, { note = it }, "Message")
        }
    }, confirmButton = {
        TextButton(onClick = { onSubmit(position, skills, qualifications, experience, note) }) { Text("Submit") }
    }, dismissButton = { TextButton(onClick = onDismiss) { Text("Cancel") } })
}
