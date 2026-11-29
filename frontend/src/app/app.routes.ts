import { Routes } from '@angular/router';
import { DashboardComponent } from './features/dashboard/dashboard.component';
import { CreateVideoComponent } from './features/create/create-video.component';
import { ProjectsComponent } from './features/projects/projects.component';
import { StoryboardComponent } from './features/storyboard/storyboard.component';
import { CharactersComponent } from './features/characters/characters.component';
import { AssetsComponent } from './features/assets/assets.component';
import { TimelineComponent } from './features/timeline/timeline.component';
import { QueueComponent } from './features/queue/queue.component';
import { EnginesComponent } from './features/engines/engines.component';
import { ModelsComponent } from './features/models/models.component';
import { SettingsComponent } from './features/settings/settings.component';

export const routes: Routes = [
  { path: '', pathMatch: 'full', redirectTo: 'dashboard' },
  { path: 'dashboard', component: DashboardComponent },
  { path: 'create', component: CreateVideoComponent },
  { path: 'projects', component: ProjectsComponent },
  { path: 'storyboard', component: StoryboardComponent },
  { path: 'storyboard/:id', component: StoryboardComponent },
  { path: 'characters', component: CharactersComponent },
  { path: 'assets', component: AssetsComponent },
  { path: 'timeline', component: TimelineComponent },
  { path: 'timeline/:id', component: TimelineComponent },
  { path: 'queue', component: QueueComponent },
  { path: 'engines', component: EnginesComponent },
  { path: 'models', component: ModelsComponent },
  { path: 'settings', component: SettingsComponent },
  { path: '**', redirectTo: 'dashboard' },
];
